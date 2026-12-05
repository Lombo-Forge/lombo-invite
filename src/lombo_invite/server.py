"""The HTTP server behind `lombo-invite serve`: the join page, its two public calls and the admin API.

Routes and answers: docs/architecture.md. What is refused and why: docs/security.md. Standard library only
(ThreadingHTTPServer); run it behind a reverse proxy that does HTTPS.
"""

import hmac
import io
import ipaddress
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

from . import avatars, core, signup, theme
from .config import Config
from .jellyfin import Jellyfin, JellyfinError
from .store import Store

WEB = Path(__file__).parent / "web"
STATIC = {
    "join.css": "text/css; charset=utf-8",
    "join.js": "text/javascript; charset=utf-8",
    "icon.svg": "image/svg+xml",
}
CODE_RE = core.CODE_RE
JOIN_PAGE = re.compile(r"/join/[^/]{1,128}")
LOOKUP = re.compile(r"/api/join/([^/]{1,128})")
REVOKE = re.compile(r"/api/admin/invites/(\d{1,9})/revoke")
MAX_BODY = 4096
MAX_IMPORT_BODY = 64 * 1024  # POST /api/admin/invites/import
MAX_IMPORT = 500  # invites in one import
TIMEOUT = 10.0  # seconds a client may stall on one socket read or write
DEADLINE = 20.0  # seconds a client has to send its whole request, however it drips it
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

Reply = tuple[int, dict[str, Any], dict[str, str] | None]


class DeadlineReader(io.RawIOBase):
    """The request's reader: every read waits at most until the connection's deadline, so a client that sends one
    byte every few seconds is dropped at DEADLINE, not kept open for ever."""

    def __init__(self, sock: socket.socket, deadline: float):
        self.sock, self.deadline = sock, deadline

    def readable(self) -> bool:
        return True

    def readinto(self, buf: Any) -> int:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("the request took too long")
        self.sock.settimeout(min(left, TIMEOUT))
        return self.sock.recv_into(buf)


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


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _import_entries(items: Any) -> list[tuple[str, int, int, str]] | None:
    """The admin API's import list as (code, days, uses, note), or None when its shape is wrong."""
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_IMPORT:
        return None
    out = []
    for item in items:
        if not isinstance(item, dict) or set(item) - {"code", "days", "uses", "note"}:
            return None
        code, days, uses, note = item.get("code"), item.get("days", 7), item.get("uses", 1), item.get("note", "")
        if not isinstance(code, str) or not _whole(days) or not _whole(uses) or not isinstance(note, str):
            return None
        out.append((code[:128], days, uses, note[:200]))
    return out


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
    look = theme.load(cfg)  # raises theme.ThemeError: a bad file stops the app at start-up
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
        return 200, body | {"welcome": cfg.welcome_text, "uses": store.uses(code), "avatars": thumbs}, None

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
            note, days, uses = data.get("note", ""), data.get("days", 7), data.get("uses", 1)
            if (
                not isinstance(note, str)
                or len(note) > 200
                or not _whole(days)
                or not _whole(uses)
                or not 1 <= uses <= core.MAX_USES
                or set(data) - {"note", "days", "uses"}
            ):
                return fail(
                    400, f'the body must be {{"note": text, "days": whole number, "uses": 1 to {core.MAX_USES}}}'
                )
            inv = store.create(note, days, now, uses)
            url = f"{cfg.public_url}/join/{inv.code}"
            body = {"ok": True, "id": inv.id, "url": url, "days": inv.days, "uses": inv.uses}
            return 201, body | {"expires_at": inv.expires_at}, None
        if route == "/api/admin/invites/import" and method == "POST":
            entries = _import_entries((data or {}).get("invites"))
            if set(data or {}) != {"invites"} or entries is None:
                return fail(
                    400,
                    f'the body must be {{"invites": [{{"code": text, "days": 1 to {core.MAX_DAYS}, '
                    f'"uses": 1 to {core.MAX_USES}, "note": text}}, ...]}} with at most {MAX_IMPORT} invites',
                )
            added, refused = store.import_codes(entries, now)
            return (
                200,
                {
                    "ok": True,
                    "added": [
                        {"index": i, "id": inv.id, "url": f"{cfg.public_url}/join/{inv.code}"} for i, inv in added
                    ],
                    "refused": [{"index": i, "reason": why} for i, why in refused],
                },
                None,
            )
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

        def setup(self) -> None:
            super().setup()
            self.rfile.close()  # the plain reader; only the socket's reference count goes
            self.rfile = io.BufferedReader(DeadlineReader(self.connection, time.monotonic() + DEADLINE))

        def client(self) -> str:
            """The address the rate limits count. Behind a trusted proxy: the last address in X-Forwarded-For (all
            the header lines joined), only when it is an IP address; else the connection's own address."""
            if cfg.trust_proxy:
                forwarded = ",".join(self.headers.get_all("X-Forwarded-For") or []).split(",")[-1].strip()
                try:
                    return str(ipaddress.ip_address(forwarded))
                except ValueError:
                    pass
            return str(self.client_address[0])

        def _headers(self, code: int, ctype: str, length: int, extra: dict[str, str] | None) -> None:
            self.connection.settimeout(TIMEOUT)  # the request is read; the answer gets the usual timeout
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
            elif path.startswith("/api/join/"):  # with anything after the code too: never log a code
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

        def _body(self, limit: int = MAX_BODY) -> tuple[dict[str, Any] | None, Reply | None]:
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            length = self.headers.get("Content-Length")
            if ctype != "application/json":
                return None, fail(415, "send Content-Type: application/json")
            if length is None or not length.isdigit():
                return None, fail(411, "send a Content-Length")
            if int(length) > limit:
                return None, fail(413, f"the body may be at most {limit} bytes")
            data = strict_json(self.rfile.read(int(length)))
            return (data, None) if data is not None else (None, fail(400, "the body must be a JSON object"))

        def _dispatch(self) -> None:
            route = urlsplit(self.path).path
            if self.path.startswith("//"):  # urlsplit reads "///api/admin" as /api/admin: refuse, never guess
                self._send(*fail(404, "not found"))
                return
            try:
                if not self._static(route):
                    self._send(*self._route(route))
            except TimeoutError:
                raise  # the request took too long: http.server drops the connection without an answer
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
            if route == "/static/theme.css":
                self._file(look.css, "text/css; charset=utf-8")
                return True
            if route == "/static/logo" and look.logo is not None and look.logo_type:
                self._file(look.logo, look.logo_type)  # an SVG gets the same strict CSP: no script runs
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
                if reply[0] == 404 or reply[1].get("message") == core.TAKEN:
                    misses.record(ip)  # a taken name counts too, so one code cannot list the server's names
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
                if method == "POST" and route in {"/api/admin/invites", "/api/admin/invites/import"}:
                    data, bad = self._body(MAX_IMPORT_BODY if route.endswith("/import") else MAX_BODY)
                    if bad:
                        return bad
                return admin(route, method, data)
            return fail(404, "not found")

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _dispatch

    host, port = bind or cfg.bind

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 64  # the listen backlog: a burst of visitors waits instead of being reset
        address_family = socket.AF_INET6 if ":" in host else socket.AF_INET

    return Server((host, port), Handler)
