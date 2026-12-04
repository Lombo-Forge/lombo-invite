"""The HTTP server behind `lombo-invite serve`: the join page, its two public calls and the admin API.

Routes and answers: docs/architecture.md. What is refused and why: docs/security.md. Standard library only
(ThreadingHTTPServer); run it behind a reverse proxy that does HTTPS.
"""

import hmac
import json
import re
import socket
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import avatars, core, signup
from .config import Config
from .jellyfin import Jellyfin, JellyfinError
from .store import Store

WEB = Path(__file__).parent / "web"
STATIC = {
    "join.css": "text/css; charset=utf-8",
    "join.js": "text/javascript; charset=utf-8",
    "icon.svg": "image/svg+xml",
}
CODE_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
JOIN_PAGE = re.compile(r"/join/[^/]{1,128}")
LOOKUP = re.compile(r"/api/join/([^/]{1,128})")
REVOKE = re.compile(r"/api/admin/invites/(\d{1,9})/revoke")
MAX_BODY = 4096
TIMEOUT = 10.0  # seconds a client may stall on one request
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

Reply = tuple[int, dict[str, Any], dict[str, str] | None]


class Limiter:
    """At most `limit` events per `window` seconds per client address. Memory is bounded (MAX_CLIENTS)."""

    MAX_CLIENTS = 4096

    def __init__(self, limit: int, window: float, clock: Callable[[], float] = time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self.seen: dict[str, deque[float]] = {}
        self.lock = threading.Lock()

    def _recent(self, client: str, now: float) -> deque[float]:
        times = self.seen.pop(client, deque())
        while times and now - times[0] >= self.window:
            times.popleft()
        return times

    def blocked(self, client: str) -> bool:
        with self.lock:
            now = self.clock()
            times = self._recent(client, now)
            if times:
                self.seen[client] = times
            return len(times) >= self.limit

    def record(self, client: str) -> None:
        with self.lock:
            now = self.clock()
            times = self._recent(client, now)
            times.append(now)
            self.seen[client] = times  # re-inserted last, so the oldest client is first
            if len(self.seen) > self.MAX_CLIENTS:
                del self.seen[next(iter(self.seen))]


def fail(code: int, message: str, extra: dict[str, str] | None = None, **more: Any) -> Reply:
    return code, {"ok": False, "message": message, **more}, extra


def strict_json(raw: bytes) -> dict[str, Any] | None:
    """A JSON object with no duplicate keys and no NaN, else None."""

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, value in pairs:
            if key in out:
                raise ValueError("duplicate key")
            out[key] = value
        return out

    def refuse(name: str) -> Any:
        raise ValueError(name)

    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates, parse_constant=refuse)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _text(data: dict[str, Any], key: str, longest: int, optional: bool = False) -> str | None:
    value = data.get(key)
    if value is None and optional:
        return None
    if not isinstance(value, str) or len(value) > longest:
        raise ValueError(key)
    return value


def make_server(
    cfg: Config,
    store: Store,
    jf: Jellyfin,
    bind: tuple[str, int] | None = None,
    clock: Callable[[], float] = time.monotonic,
    log: Callable[[str], None] | None = None,
) -> ThreadingHTTPServer:
    """Build the server (not started). `bind` overrides BIND (tests use port 0)."""
    pictures, _ = avatars.scan(cfg.avatar_dir)
    thumbs = [{"id": a.id, "name": a.name, "thumb": avatars.data_uri(a)} for a in pictures]
    alerts = signup.Alerts(cfg.webhook_url, clock)
    traffic = Limiter(60, 60.0, clock)  # public API calls per address per minute
    misses = Limiter(10, 3600.0, clock)  # bad or spent codes per address per hour
    admin_fails = Limiter(10, 60.0, clock)  # wrong admin tokens per address per minute
    token = (cfg.admin_token or "").encode()
    page = (WEB / "join.html").read_bytes()

    def say(text: str) -> None:
        (log or (lambda t: print(t, file=sys.stderr, flush=True)))(text)

    def lookup(code: str) -> Reply:
        if not CODE_RE.fullmatch(code) or not store.is_open(code, time.time()):
            return fail(404, core.BAD_LINK)
        pin = {
            "min_length": cfg.pin_min_length,
            "max_length": core.MAX_PIN_DIGITS if cfg.pin_digits_only else core.MAX_PASSWORD,
            "digits_only": cfg.pin_digits_only,
        }
        body = {"ok": True, "site_name": cfg.site_name, "jellyfin_url": cfg.jellyfin_public_url, "pin": pin}
        return 200, body | {"avatars": thumbs}, None

    def join(data: dict[str, Any]) -> Reply:
        try:
            code = _text(data, "code", 128) or ""
            name = _text(data, "name", 64) or ""
            pin = _text(data, "pin", 256) or ""
            avatar = _text(data, "avatar", 64, optional=True)
        except ValueError as e:
            return fail(400, f"'{e}' is missing or not text")
        if set(data) - {"code", "name", "pin", "avatar"}:
            return fail(400, "unknown fields")
        if not CODE_RE.fullmatch(code):
            return fail(404, core.BAD_LINK, field="code")
        try:
            joined = signup.redeem(cfg, store, jf, alerts, pictures, code, name, pin, avatar)
        except core.Refused as e:
            return fail(404 if e.field == "code" else 422, str(e), field=e.field)
        return 200, {"ok": True, "name": joined.name, "picture_set": joined.picture_set}, None

    def invite_row(r: dict[str, Any]) -> dict[str, Any]:
        code = r.pop("code")
        return r | {"url": f"{cfg.public_url}/join/{code}" if code else None}

    def admin(route: str, method: str, data: dict[str, Any] | None) -> Reply:
        now = time.time()
        if route == "/api/admin/invites" and method == "GET":
            return 200, {"ok": True, "invites": [invite_row(r) for r in store.listing(now)]}, None
        if route == "/api/admin/invites" and method == "POST":
            data = data or {}
            note, days = data.get("note", ""), data.get("days", 7)
            if not isinstance(note, str) or len(note) > 200 or not isinstance(days, int) or isinstance(days, bool):
                return fail(400, 'the body must be {"note": text, "days": whole number}')
            inv = store.create(note, days, now)
            url = f"{cfg.public_url}/join/{inv.code}"
            return 201, {"ok": True, "id": inv.id, "url": url, "days": inv.days, "expires_at": inv.expires_at}, None
        looked = REVOKE.fullmatch(route)
        if looked and method == "POST":
            if store.revoke(int(looked.group(1)), now):
                return 200, {"ok": True}, None
            return fail(404, "there is no open invite with that id")
        return fail(404, "not found")

    class Handler(BaseHTTPRequestHandler):
        server_version = "lombo-invite"
        sys_version = ""
        timeout = TIMEOUT
        protocol_version = "HTTP/1.0"

        def log_message(self, format: str, *args: Any) -> None:  # silence the default access log
            pass

        def client(self) -> str:
            if cfg.trust_proxy:
                forwarded = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
                if forwarded:
                    return forwarded[:64]
            return str(self.client_address[0])

        def _headers(self, code: int, ctype: str, length: int, extra: dict[str, str] | None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")  # the page's address holds the code
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", CSP)
            for name, value in (extra or {}).items():
                self.send_header(name, value)
            self.end_headers()

        def _log(self, code: int) -> None:
            path = urlsplit(self.path).path
            if path.startswith("/join/"):
                shape = "/join/{code}"
            elif LOOKUP.fullmatch(path):
                shape = "/api/join/{code}"
            else:
                shape = re.sub(r"[^A-Za-z0-9/_.-]", "?", path)[:40]
            say(f"[web] {self.client()} {self.command} {shape} -> {code}")

        def _send(self, code: int, payload: dict[str, Any], extra: dict[str, str] | None = None) -> None:
            data = json.dumps(payload).encode()
            self._headers(code, "application/json", len(data), extra)
            if self.command != "HEAD":
                self.wfile.write(data)
            self._log(code)

        def _file(self, data: bytes, ctype: str) -> None:
            self._headers(200, ctype, len(data), None)
            if self.command != "HEAD":
                self.wfile.write(data)
            self._log(200)

        def _body(self) -> tuple[dict[str, Any] | None, Reply | None]:
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            length = self.headers.get("Content-Length")
            if ctype != "application/json":
                return None, fail(415, "send Content-Type: application/json")
            if length is None or not length.isdigit():
                return None, fail(411, "send a Content-Length")
            if int(length) > MAX_BODY:
                return None, fail(413, f"the body may be at most {MAX_BODY} bytes")
            data = strict_json(self.rfile.read(int(length)))
            return (data, None) if data is not None else (None, fail(400, "the body must be a JSON object"))

        def _dispatch(self) -> None:
            route = urlsplit(self.path).path
            try:
                if not self._static(route):
                    self._send(*self._route(route))
            except JellyfinError as e:
                say(f"[FAIL] {e}")
                self._send(*fail(502, "Can't reach the server right now. Wait a minute and try again."))
            except Exception as e:  # noqa: BLE001  # one bad request must never stop the server
                say(f"[FAIL] {type(e).__name__}")
                self._send(*fail(500, "Something went wrong."))

        def _static(self, route: str) -> bool:
            if self.command not in {"GET", "HEAD"}:
                return False
            if JOIN_PAGE.fullmatch(route):
                self._file(page, "text/html; charset=utf-8")
                return True
            name = route.removeprefix("/static/")
            if route.startswith("/static/") and name in STATIC:
                self._file((WEB / name).read_bytes(), STATIC[name])
                return True
            return False

        def _route(self, route: str) -> Reply:
            ip = self.client()
            method = self.command
            if route == "/healthz":
                return (
                    (200, {"ok": True}, None) if method in {"GET", "HEAD"} else fail(405, "use GET", {"Allow": "GET"})
                )
            if route.startswith("/api/join"):
                if misses.blocked(ip) or traffic.blocked(ip):
                    return fail(429, "Too many tries. Wait a while and try again.", {"Retry-After": "600"})
                traffic.record(ip)
                looked = LOOKUP.fullmatch(route)
                if looked and method == "GET":
                    reply = lookup(looked.group(1))
                elif route == "/api/join" and method == "POST":
                    data, bad = self._body()
                    reply = bad or join(data or {})
                else:
                    return fail(404, "not found")
                if reply[0] == 404:
                    misses.record(ip)
                return reply
            if route.startswith("/api/admin/"):
                if not token:
                    return fail(404, "not found")  # the admin API is off
                if admin_fails.blocked(ip):
                    return fail(429, "too many failed tries; wait a minute", {"Retry-After": "60"})
                scheme, _, given = (self.headers.get("Authorization") or "").partition(" ")
                if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), token):
                    admin_fails.record(ip)
                    return fail(401, "unauthorized", {"WWW-Authenticate": "Bearer"})
                data = None
                if method == "POST" and route == "/api/admin/invites":
                    data, bad = self._body()
                    if bad:
                        return bad
                return admin(route, method, data)
            return fail(404, "not found")

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _dispatch

    host, port = bind or cfg.bind

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        address_family = socket.AF_INET6 if ":" in host else socket.AF_INET

    return Server((host, port), Handler)
