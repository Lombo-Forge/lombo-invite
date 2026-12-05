"""A fake Jellyfin and a fake webhook on localhost, so tests need no real server."""

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from lombo_invite.config import from_env
from lombo_invite.jellyfin import Jellyfin
from lombo_invite.signup import Alerts
from lombo_invite.store import Store

KEY = "good-key"


class FakeJellyfin:
    """Users, POST /Users/New (400 for a name in any case), POST /UserImage (base64 only, like 12.4).

    Failure switches: `create_status` answers POST /Users/New with that status; `drop_after_create` makes the
    user and then closes the connection with no answer; `drop_create` closes it without making anything;
    `users_fail_after` makes GET /Users answer 500 after that many calls; `image_status` fails the picture."""

    def __init__(self) -> None:
        self.users: list[dict[str, Any]] = [
            {"Id": "a0", "Name": "Boss", "Policy": {"IsAdministrator": True}},
            {"Id": "u1", "Name": "Sam", "Policy": {"IsAdministrator": False}},
        ]
        self.passwords: dict[str, str] = {}
        self.images: dict[str, tuple[str, bytes]] = {}
        self.calls: list[tuple[str, str]] = []
        self.create_status: int | None = None
        self.drop_after_create = False
        self.drop_create = False
        self.users_fail_after: int | None = None
        self.image_status: int | None = None
        self.policy_status: int | None = None
        self.delete_status: int | None = None
        self.next_id = 100
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def _reply(self, code: int, payload: Any = None) -> None:
                data = json.dumps(payload).encode() if payload is not None else b""
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _drop(self) -> None:
                self.close_connection = True
                self.connection.shutdown(2)

            def do_GET(self) -> None:
                outer.calls.append(("GET", self.path))
                if self.path == "/System/Info/Public":
                    return self._reply(200, {"ServerName": "Fake", "Version": "12.4.0"})
                if self.headers.get("Authorization") != f'MediaBrowser Token="{KEY}"':
                    return self._reply(401)
                if self.path == "/System/Info":
                    return self._reply(200, {"ServerName": "Fake"})
                if self.path.startswith("/Users/") and self.path[7:] in {u["Id"] for u in outer.users}:
                    user = next(u for u in outer.users if u["Id"] == self.path[7:])
                    return self._reply(200, user)
                if self.path == "/Users":
                    n = sum(1 for c in outer.calls if c == ("GET", "/Users"))
                    if outer.users_fail_after is not None and n > outer.users_fail_after:
                        return self._reply(500)
                    return self._reply(200, outer.users)
                return self._reply(404)

            def do_POST(self) -> None:
                outer.calls.append(("POST", self.path))
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if self.headers.get("Authorization") != f'MediaBrowser Token="{KEY}"':
                    return self._reply(401)
                if self.path == "/Users/New":
                    if outer.drop_create:
                        return self._drop()
                    if outer.create_status:
                        return self._reply(outer.create_status)
                    data = json.loads(body)
                    if any(u["Name"].lower() == data["Name"].lower() for u in outer.users):
                        return self._reply(400)
                    policy = {"IsAdministrator": False, "LoginAttemptsBeforeLockout": -1, "IsDisabled": False}
                    user = {"Id": f"n{outer.next_id}", "Name": data["Name"], "Policy": policy}
                    outer.next_id += 1
                    outer.users.append(user)
                    outer.passwords[user["Id"]] = data["Password"]
                    if outer.drop_after_create:
                        return self._drop()
                    return self._reply(200, user)
                if self.path.startswith("/Users/") and self.path.endswith("/Policy"):
                    if outer.policy_status:
                        return self._reply(outer.policy_status)
                    user = next(u for u in outer.users if u["Id"] == self.path.split("/")[2])
                    user["Policy"] = json.loads(body)
                    return self._reply(204)
                if self.path.startswith("/UserImage?userId="):
                    if outer.image_status:
                        return self._reply(outer.image_status)
                    try:
                        raw = base64.b64decode(body, validate=True)
                    except ValueError:
                        return self._reply(500)  # what 12.4 does with raw image bytes
                    outer.images[self.path.split("=", 1)[1]] = (self.headers["Content-Type"], raw)
                    return self._reply(204)
                return self._reply(404)

            def do_DELETE(self) -> None:
                outer.calls.append(("DELETE", self.path))
                if self.headers.get("Authorization") != f'MediaBrowser Token="{KEY}"':
                    return self._reply(401)
                if outer.delete_status:
                    return self._reply(outer.delete_status)
                outer.users = [u for u in outer.users if f"/Users/{u['Id']}" != self.path]
                return self._reply(204)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()

    def created(self) -> list[str]:
        return [u["Name"] for u in self.users if u["Id"].startswith("n")]


class FakeHook:
    def __init__(self) -> None:
        self.messages: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_POST(self) -> None:
                outer.messages.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["content"])
                self.send_response(204)
                self.end_headers()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/hook"
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()


@pytest.fixture
def fake():
    f = FakeJellyfin()
    yield f
    f.server.shutdown()


@pytest.fixture
def hook():
    h = FakeHook()
    yield h
    h.server.shutdown()


@pytest.fixture
def env(fake, hook, tmp_path):
    return {
        "LOMBO_INVITE_JELLYFIN_URL": fake.url,
        "LOMBO_INVITE_JELLYFIN_API_KEY": KEY,
        "LOMBO_INVITE_PUBLIC_URL": "https://invite.example.com",
        "LOMBO_INVITE_DB_FILE": str(tmp_path / "invites.db"),
        "LOMBO_INVITE_WEBHOOK_URL": hook.url,
    }


@pytest.fixture
def cfg(env):
    return from_env(env)


@pytest.fixture
def store(cfg):
    return Store(cfg.db_file)


@pytest.fixture
def jf(fake):
    return Jellyfin(fake.url, KEY, timeout=5)


@pytest.fixture
def alerts(hook):
    return Alerts(hook.url)
