"""The HTTP server: the page, the two public calls, the rate limits and the admin API."""

import http.client
import json
import threading
import time

import pytest

from lombo_invite import avatars, core
from lombo_invite.config import from_env
from lombo_invite.server import Limiter, make_server, strict_json
from lombo_invite.store import Store

TOKEN = "t" * 32


class Client:
    def __init__(self, port: int):
        self.port = port

    def __call__(self, method, path, body=None, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = dict(headers or {})
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        payload = r.read()
        conn.close()
        try:
            parsed = json.loads(payload) if payload else None
        except ValueError:
            parsed = payload
        return r.status, parsed, dict(r.getheaders())


@pytest.fixture
def app(env, jf, fake, hook):
    """Start the server on a free port. Returns (client, store, log lines, clock)."""

    def start(**settings):
        cfg = from_env(env | {f"LOMBO_INVITE_{k}": v for k, v in settings.items()})
        store = Store(cfg.db_file)
        lines = []
        clock = [1000.0]
        srv = make_server(cfg, store, jf, bind=("127.0.0.1", 0), clock=lambda: clock[0], log=lines.append)
        threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
        servers.append(srv)
        return Client(srv.server_address[1]), store, lines, clock

    servers = []
    yield start
    for s in servers:
        s.shutdown()
        s.server_close()


def new_code(store):
    return store.create("", 7, time.time()).code


def test_the_page_and_its_files_with_safe_headers(app):
    c, *_ = app()
    status, body, h = c("GET", "/join/abcdefgh12345678")
    assert status == 200
    assert b"<html" in body
    assert h["Content-Type"].startswith("text/html")
    assert h["Referrer-Policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert h["Cache-Control"] == "no-store"
    assert h["X-Frame-Options"] == "DENY"
    for name, kind in [("join.js", "javascript"), ("join.css", "css"), ("icon.svg", "svg")]:
        status, _, h = c("GET", f"/static/{name}")
        assert status == 200
        assert kind in h["Content-Type"]
    assert c("GET", "/static/../server.py")[0] == 404
    assert c("GET", "/static/join.html")[0] == 404
    assert c("GET", "/join/a/b")[0] == 404
    assert c("HEAD", "/join/abcdefgh")[0] == 200
    assert c("GET", "/healthz")[:2] == (200, {"ok": True})
    assert c("POST", "/healthz", raw=b"")[0] == 405
    assert c("GET", "/")[0] == 404


def test_lookup_gives_the_page_what_it_needs_only_for_an_open_code(app):
    c, store, lines, _ = app(SITE_NAME="Our Server", JELLYFIN_PUBLIC_URL="https://jf.example.com")
    code = new_code(store)
    status, body, _ = c("GET", f"/api/join/{code}")
    assert status == 200
    assert body["site_name"] == "Our Server"
    assert body["jellyfin_url"] == "https://jf.example.com"
    assert body["pin"] == {"min_length": 6, "max_length": 12, "digits_only": True}
    assert len(body["avatars"]) == 12
    assert body["avatars"][0]["thumb"].startswith("data:image/png;base64,")
    assert c("GET", "/api/join/nonsense-code-xx")[0] == 404
    assert c("GET", "/api/join/sh")[0] == 404  # not even the shape of a code
    assert all(code not in line for line in lines)  # the code is never logged
    assert any("/api/join/{code} -> 200" in line for line in lines)


def test_password_mode_is_passed_to_the_page(app):
    c, store, *_ = app(PIN_DIGITS_ONLY="false", PIN_MIN_LENGTH="8")
    body = c("GET", f"/api/join/{new_code(store)}")[1]
    assert body["pin"] == {"min_length": 8, "max_length": core.MAX_PASSWORD, "digits_only": False}


def test_join_makes_the_account(app, fake):
    c, store, *_ = app()
    code = new_code(store)
    pic = avatars.scan(None)[0][3].id
    status, body, _ = c("POST", "/api/join", {"code": code, "name": "Pat42", "pin": "482915", "avatar": pic})
    assert (status, body) == (200, {"ok": True, "name": "Pat42", "picture_set": True})
    assert fake.created() == ["Pat42"]
    assert c("GET", f"/api/join/{code}")[0] == 404  # spent


def test_join_refusals_say_which_field(app, fake):
    c, store, *_ = app()
    code = new_code(store)
    status, body, _ = c("POST", "/api/join", {"code": code, "name": "sam", "pin": "482915", "avatar": None})
    assert status == 422
    assert body["field"] == "name"
    assert body["message"] == core.TAKEN
    status, body, _ = c("POST", "/api/join", {"code": code, "name": "Pat42", "pin": "123456"})
    assert status == 422
    assert body["field"] == "pin"
    status, body, _ = c("POST", "/api/join", {"code": "wrongwrongwrong1", "name": "Pat42", "pin": "482915"})
    assert status == 404
    assert body["field"] == "code"
    assert c("POST", "/api/join", {"code": "x", "name": "Pat42", "pin": "482915"})[0] == 404
    assert not fake.created()


def test_jellyfin_trouble_is_a_502_without_detail(app, fake):
    c, store, lines, _ = app()
    fake.create_status = 500
    status, body, _ = c("POST", "/api/join", {"code": new_code(store), "name": "Pat42", "pin": "482915"})
    assert status == 502
    assert "500" not in body["message"]
    assert any("HTTP 500" in line for line in lines)


def test_a_bug_is_a_500_and_the_server_keeps_going(app, jf, monkeypatch):
    c, store, lines, _ = app()

    def boom():
        raise RuntimeError("secret detail")

    monkeypatch.setattr(jf, "users", boom)
    status, body, _ = c("POST", "/api/join", {"code": new_code(store), "name": "Pat42", "pin": "482915"})
    assert status == 500
    assert "secret" not in json.dumps(body)
    assert "[FAIL] RuntimeError" in lines
    assert c("GET", "/healthz")[0] == 200


@pytest.mark.parametrize(
    ("raw", "headers", "status"),
    [
        (b'{"code":"x"}', {"Content-Type": "text/plain"}, 415),
        (b"x" * 5000, {"Content-Type": "application/json"}, 413),
        (b'{"code":"a","code":"b","name":"x","pin":"1"}', {"Content-Type": "application/json"}, 400),
        (b"[1]", {"Content-Type": "application/json"}, 400),
        (b'{"code":"abcdefgh","name":5,"pin":"1"}', {"Content-Type": "application/json"}, 400),
        (b'{"code":"abcdefgh","name":"x","pin":"1","extra":1}', {"Content-Type": "application/json"}, 400),
        (b'{"code":NaN}', {"Content-Type": "application/json"}, 400),
    ],
)
def test_bodies_are_strict(app, raw, headers, status):
    c, *_ = app()
    assert c("POST", "/api/join", raw=raw, headers=headers)[0] == status


def test_a_body_without_length_is_refused(app):
    c, *_ = app()
    conn = http.client.HTTPConnection("127.0.0.1", c.port, timeout=10)
    conn.putrequest("POST", "/api/join")
    conn.putheader("Content-Type", "application/json")
    conn.endheaders()
    assert conn.getresponse().status == 411
    conn.close()


def test_wrong_codes_are_rate_limited_per_address(app):
    c, store, _, clock = app()
    good = new_code(store)
    for i in range(10):
        assert c("GET", f"/api/join/wrongcode{i:07d}")[0] == 404
    status, _, h = c("GET", f"/api/join/{good}")
    assert status == 429
    assert "Retry-After" in h
    clock[0] += 3600
    assert c("GET", f"/api/join/{good}")[0] == 200


def test_all_public_calls_are_rate_limited(app):
    c, store, *_ = app()
    good = new_code(store)
    for _ in range(60):
        c("GET", f"/api/join/{good}")
    assert c("GET", f"/api/join/{good}")[0] == 429
    assert c("GET", "/join/abcdefgh")[0] == 200  # the page itself is not counted


def test_behind_a_proxy_each_visitor_is_counted_on_its_own(app):
    c, *_ = app(TRUST_PROXY="true")
    for i in range(10):
        c("GET", f"/api/join/wrongcode{i:07d}", headers={"X-Forwarded-For": "203.0.113.7"})
    assert c("GET", "/api/join/wrongcode0000000", headers={"X-Forwarded-For": "203.0.113.7"})[0] == 429
    assert c("GET", "/api/join/wrongcode0000000", headers={"X-Forwarded-For": "1.2.3.4, 203.0.113.8"})[0] == 404


def test_without_trust_proxy_the_header_is_ignored(app):
    c, *_ = app()
    for i in range(10):
        c("GET", f"/api/join/wrongcode{i:07d}", headers={"X-Forwarded-For": f"203.0.113.{i}"})
    assert c("GET", "/api/join/wrongcode0000000", headers={"X-Forwarded-For": "198.51.100.1"})[0] == 429


def test_admin_api_is_off_without_a_token(app):
    c, *_ = app()
    assert c("GET", "/api/admin/invites", headers={"Authorization": "Bearer " + TOKEN})[0] == 404


def test_admin_api_create_list_revoke(app):
    c, *_ = app(ADMIN_TOKEN=TOKEN)
    auth = {"Authorization": "Bearer " + TOKEN}
    status, body, _ = c("POST", "/api/admin/invites", {"note": "for Pat", "days": 3}, headers=auth)
    assert status == 201
    assert body["url"].startswith("https://invite.example.com/join/")
    assert body["days"] == 3
    status, body, _ = c("GET", "/api/admin/invites", headers=auth)
    row = body["invites"][0]
    assert status == 200
    assert row["status"] == "open"
    assert row["note"] == "for Pat"
    assert "code" not in row
    assert c("POST", f"/api/admin/invites/{row['id']}/revoke", headers=auth, raw=b"")[0] == 200
    assert c("POST", f"/api/admin/invites/{row['id']}/revoke", headers=auth, raw=b"")[0] == 404
    assert c("GET", "/api/admin/invites", headers=auth)[1]["invites"][0]["url"] is None
    assert c("POST", "/api/admin/invites", {"days": "7"}, headers=auth)[0] == 400
    assert c("POST", "/api/admin/invites", {"days": True}, headers=auth)[0] == 400
    assert c("DELETE", "/api/admin/invites", headers=auth)[0] == 404
    assert c("POST", "/api/admin/invites", raw=b"{}", headers=auth)[0] == 415


def test_admin_api_refuses_wrong_tokens_and_slows_guessing(app):
    c, _, _, clock = app(ADMIN_TOKEN=TOKEN)
    status, _, h = c("GET", "/api/admin/invites", headers={"Authorization": "Bearer nope"})
    assert status == 401
    assert h["WWW-Authenticate"] == "Bearer"
    assert c("GET", "/api/admin/invites")[0] == 401
    for _ in range(8):
        c("GET", "/api/admin/invites", headers={"Authorization": "Basic " + TOKEN})
    assert c("GET", "/api/admin/invites", headers={"Authorization": "Bearer " + TOKEN})[0] == 429
    clock[0] += 60
    assert c("GET", "/api/admin/invites", headers={"Authorization": "Bearer " + TOKEN})[0] == 200


def test_limiter_forgets_old_events_and_stays_bounded():
    t = [0.0]
    lim = Limiter(2, 10.0, clock=lambda: t[0])
    lim.record("a")
    lim.record("a")
    assert lim.blocked("a")
    assert not lim.blocked("b")
    t[0] = 10.0
    assert not lim.blocked("a")
    assert "a" not in lim.seen
    lim.MAX_CLIENTS = 3
    for name in "wxyz":
        lim.record(name)
    assert set(lim.seen) == {"x", "y", "z"}


def test_strict_json():
    assert strict_json(b'{"a": 1}') == {"a": 1}
    assert strict_json(b'{"a": 1, "a": 2}') is None
    assert strict_json(b"\xff") is None
    assert strict_json(b'"x"') is None
