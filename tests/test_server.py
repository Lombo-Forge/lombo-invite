"""The HTTP server: the page, the two public calls, the rate limits and the admin API."""

import http.client
import json
import socket
import threading
import time

import pytest

from lombo_invite import avatars, core, server, theme
from lombo_invite.config import from_env
from lombo_invite.jellyfin import JellyfinError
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


def raw_request(port, data, drip=0.0):
    """Send bytes on a socket (one at a time with `drip` seconds between them) and read the answer."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        try:
            for i in range(len(data)) if drip else [None]:
                s.sendall(data if i is None else data[i : i + 1])
                time.sleep(drip)
        except OSError:
            pass  # the server hung up
        try:
            return s.recv(4096)
        except OSError:
            return b""


def test_every_forwarded_for_line_is_read_and_the_last_address_counts(app):
    c, _, lines, _ = app(TRUST_PROXY="true")
    req = (
        b"GET /api/join/wrongcode0000000 HTTP/1.0\r\n"
        b"X-Forwarded-For: 203.0.113.50\r\n"
        b"X-Forwarded-For: 1.2.3.4, 198.51.100.77\r\n\r\n"
    )
    for _ in range(10):
        assert b" 404 " in raw_request(c.port, req)
    assert all("198.51.100.77" in line for line in lines)
    # a client that adds its own first line cannot pick the address that is counted
    assert c("GET", "/api/join/wrongcode0000000", headers={"X-Forwarded-For": "198.51.100.77"})[0] == 429


@pytest.mark.parametrize("value", ["not-an-ip <script>", "", "1.2.3.4, evil\x7f", "999.1.1.1"])
def test_a_forwarded_for_that_is_not_an_address_falls_back_to_the_peer(app, value):
    c, _, lines, _ = app(TRUST_PROXY="true")
    c("GET", "/healthz", headers={"X-Forwarded-For": value})
    for _ in range(100):  # the line is written just after the answer
        if lines:
            break
        time.sleep(0.01)
    assert lines == ["[web] 127.0.0.1 GET /healthz -> 200"]


def test_a_dripping_client_is_dropped_at_the_deadline(app, monkeypatch):
    monkeypatch.setattr(server, "DEADLINE", 1.0)
    c, *_ = app()
    start = time.monotonic()
    answer = raw_request(c.port, b"GET /healthz HTTP/1.0\r\nX-A: " + b"a" * 40 + b"\r\n\r\n", drip=0.1)
    assert answer == b""  # dropped, no answer
    assert time.monotonic() - start < 3.5  # without the deadline: about 5 s, then an answer
    assert c("GET", "/healthz")[0] == 200  # a normal request still gets its answer


def test_a_slow_signup_still_gets_its_answer_after_the_deadline(app, jf, monkeypatch):
    monkeypatch.setattr(server, "DEADLINE", 0.5)
    c, store, *_ = app()
    real = jf.users

    def slow():
        time.sleep(1.0)  # Jellyfin is slow; the request itself was read in time
        return real()

    monkeypatch.setattr(jf, "users", slow)
    status, body, _ = c("POST", "/api/join", {"code": new_code(store), "name": "Pat42", "pin": "482915"})
    assert (status, body["ok"]) == (200, True)


def test_a_taken_name_counts_as_a_miss(app, fake):
    c, store, _, clock = app()
    code = new_code(store)
    fake.users += [{"Id": f"x{i}", "Name": f"Friend{i}", "Policy": {}} for i in range(10)]
    for i in range(10):
        status, body, _ = c("POST", "/api/join", {"code": code, "name": f"Friend{i}", "pin": "482915"})
        assert (status, body["message"]) == (422, core.TAKEN)
    assert c("POST", "/api/join", {"code": code, "name": "Pat42", "pin": "482915"})[0] == 429
    assert store.is_open(code, time.time())
    clock[0] += 3600
    assert c("POST", "/api/join", {"code": code, "name": "Pat42", "pin": "482915"})[0] == 200


def test_lookup_says_how_many_uses_and_the_welcome_text(app):
    c, store, *_ = app(WELCOME_TEXT="Hi from the family server <b>!</b>")
    body = c("GET", f"/api/join/{store.create('', 7, time.time(), uses=5).code}")[1]
    assert body["uses"] == 5
    assert body["welcome"] == "Hi from the family server <b>!</b>"  # the page shows it with textContent
    assert c("GET", f"/api/join/{new_code(store)}")[1]["uses"] == 1


def test_admin_api_uses_and_import(app):
    c, *_ = app(ADMIN_TOKEN=TOKEN)
    auth = {"Authorization": "Bearer " + TOKEN}
    status, body, _ = c("POST", "/api/admin/invites", {"note": "family", "days": 3, "uses": 4}, headers=auth)
    assert (status, body["uses"]) == (201, 4)
    for bad in ({"uses": 0}, {"uses": 1001}, {"uses": "2"}, {"uses": True}, {"other": 1}):
        assert c("POST", "/api/admin/invites", bad, headers=auth)[0] == 400
    invites = [
        {"code": "Our-Own-Code-001", "days": 10, "uses": 2, "note": "own"},
        {"code": "weakcode1"},
        {"code": "Our-Own-Code-001"},
        {"code": "Second_code_0002"},
    ]
    status, body, _ = c("POST", "/api/admin/invites/import", {"invites": invites}, headers=auth)
    assert status == 200
    assert [a["index"] for a in body["added"]] == [1, 4]
    assert body["added"][0]["url"] == "https://invite.example.com/join/Our-Own-Code-001"
    assert [(r["index"], r["reason"]) for r in body["refused"]] == [
        (2, "the code is shorter than 12 characters"),
        (3, "that code is already there"),
    ]
    assert "Our-Own-Code-001" not in json.dumps(body["refused"])
    row = c("GET", "/api/admin/invites", headers=auth)[1]["invites"][1]
    assert (row["note"], row["uses"], row["used"], row["names"]) == ("own", 2, 0, [])
    for bad in (
        {"invites": []},
        {"invites": [{"code": 5}]},
        {"invites": [{"code": "Our-Own-Code-009", "days": "7"}]},
        {"invites": [{"code": "Our-Own-Code-009", "extra": 1}]},
        {"invites": ["Our-Own-Code-009"]},
        {"invites": [{"code": "Our-Own-Code-009"}], "more": 1},
        {"invites": [{"code": f"Our-Own-Code-{i:04d}"} for i in range(server.MAX_IMPORT + 1)]},
    ):
        assert c("POST", "/api/admin/invites/import", bad, headers=auth)[0] in {400, 413}
    big = {"invites": [{"code": "x" * 60, "note": "n" * 200}] * 400}
    assert c("POST", "/api/admin/invites/import", big, headers=auth)[0] == 413


def test_admin_revoke_while_a_signup_is_in_flight(app, jf, monkeypatch):
    c, store, *_ = app(ADMIN_TOKEN=TOKEN)
    auth = {"Authorization": "Bearer " + TOKEN}
    code = new_code(store)
    inv_id = store.listing(time.time())[0]["id"]
    started, go_on = threading.Event(), threading.Event()
    real = jf.users

    def waiting():
        started.set()
        go_on.wait(5)
        raise JellyfinError("GET /Users: HTTP 503", 503)

    monkeypatch.setattr(jf, "users", waiting)
    result = []
    t = threading.Thread(
        target=lambda: result.append(c("POST", "/api/join", {"code": code, "name": "Pat42", "pin": "482915"}))
    )
    t.start()
    started.wait(5)
    assert c("POST", f"/api/admin/invites/{inv_id}/revoke", headers=auth, raw=b"")[0] == 200
    go_on.set()
    t.join()
    monkeypatch.setattr(jf, "users", real)
    assert result[0][0] == 502
    assert not store.is_open(code, time.time())  # the failed signup did not reopen it
    assert c("GET", f"/api/join/{code}")[0] == 404


def test_the_default_theme_is_empty_and_there_is_no_logo(app):
    c, *_ = app()
    status, body, h = c("GET", "/static/theme.css")
    assert (status, body or b"", h["Content-Type"]) == (200, b"", "text/css; charset=utf-8")
    assert c("GET", "/static/logo")[0] == 404
    assert b"../static/theme.css" in c("GET", "/join/abcdefgh12345678")[1]


SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    b'<script>alert(1)</script><rect width="10" height="10"/></svg>'
)


def test_an_admins_own_look_is_served_as_files_under_the_same_csp(app, tmp_path):
    (tmp_path / "logo.svg").write_bytes(SVG)
    (tmp_path / "mine.css").write_text("h1 { letter-spacing: .05em; }\n")
    c, *_ = app(ACCENT_COLOR="#2a9d8f", LOGO_FILE=str(tmp_path / "logo.svg"), THEME_CSS=str(tmp_path / "mine.css"))
    status, css, h = c("GET", "/static/theme.css")
    assert status == 200
    assert b"--ember: #2a9d8f" in css
    assert b"url(logo)" in css
    assert css.endswith(b"h1 { letter-spacing: .05em; }\n")
    status, logo, h = c("GET", "/static/logo")
    assert (status, logo, h["Content-Type"]) == (200, SVG, "image/svg+xml")
    assert h["Content-Security-Policy"] == server.CSP  # no script in the SVG can run
    assert h["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize(
    ("name", "data", "why"),
    [
        ("logo.png", b"GIF89a", "not a PNG"),
        ("logo.jpg", b"\x89PNG\r\n\x1a\n", "not a JPEG"),
        ("logo.svg", b"<html>", "not a SVG"),
        ("logo.png", b"\x89PNG\r\n\x1a\n" + b"x" * 300_000, "larger than 256 KB"),
    ],
)
def test_a_bad_logo_stops_the_app_at_start_up(env, store, jf, tmp_path, name, data, why):
    (tmp_path / name).write_bytes(data)
    cfg = from_env(env | {"LOMBO_INVITE_LOGO_FILE": str(tmp_path / name)})
    with pytest.raises(theme.ThemeError, match=why):
        make_server(cfg, store, jf, bind=("127.0.0.1", 0))


def test_a_bad_theme_file_stops_the_app_at_start_up(env, store, jf, tmp_path):
    (tmp_path / "bad.css").write_bytes(b"\xff\xfe")
    with pytest.raises(theme.ThemeError, match="UTF-8"):
        theme.load(from_env(env | {"LOMBO_INVITE_THEME_CSS": str(tmp_path / "bad.css")}))
    with pytest.raises(theme.ThemeError, match="THEME_CSS"):
        theme.load(from_env(env | {"LOMBO_INVITE_THEME_CSS": str(tmp_path / "missing.css")}))
    (tmp_path / "ok.png").write_bytes(b"\x89PNG\r\n\x1a\nrest")
    look = theme.load(from_env(env | {"LOMBO_INVITE_LOGO_FILE": str(tmp_path / "ok.png")}))
    assert (look.logo_type, look.css) == ("image/png", b".brand { display: block; background-image: url(logo); }\n")


def test_a_code_is_never_logged_even_with_a_suffix_and_double_slashes_are_refused(app):
    c, store, lines, _ = app()
    code = new_code(store)
    assert c("GET", f"/api/join/{code}/")[0] == 404
    assert c("GET", "///api/admin/invites")[0] == 404  # not read as /api/admin/invites
    for _ in range(100):  # the lines are written just after the answers
        if len(lines) == 2:
            break
        time.sleep(0.01)
    assert lines[0] == "[web] 127.0.0.1 GET /api/join/{code} -> 404"
    assert code not in "".join(lines)
