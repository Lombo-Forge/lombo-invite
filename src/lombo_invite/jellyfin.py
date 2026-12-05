"""A small Jellyfin client, standard library only: the calls a signup needs.

Authentication uses an API key (Jellyfin: Dashboard > API Keys) in the Authorization header.
Every failure becomes a JellyfinError with a short message; `status` is the HTTP status, or None when no
answer arrived (a timeout, a dropped connection), which is when the account may have been made anyway.
Verified against Jellyfin 12.4.0.
"""

import base64
import json
import urllib.error
import urllib.request
from typing import Any, cast
from urllib.parse import quote


class JellyfinError(Exception):
    """A request failed. The message names the path and the reason."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class Jellyfin:
    def __init__(self, base_url: str, api_key: str, timeout: float = 15):
        self.base = base_url.rstrip("/")
        self.key = api_key
        self.timeout = timeout

    def _call(
        self, method: str, path: str, body: bytes | None = None, ctype: str = "application/json", auth: bool = True
    ) -> Any:
        # S310 is silenced here and below: config.py only accepts http(s) URLs.
        req = urllib.request.Request(self.base + path, data=body, method=method)  # noqa: S310
        if body is not None:
            req.add_header("Content-Type", ctype)
        if auth:
            req.add_header("Authorization", f'MediaBrowser Token="{self.key}"')
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                data = resp.read()
        except urllib.error.HTTPError as e:  # an answer arrived: Jellyfin said no
            raise JellyfinError(f"{method} {path.split('?')[0]}: HTTP {e.code}", e.code) from e
        except (urllib.error.URLError, OSError) as e:  # no answer: it may or may not have acted
            raise JellyfinError(f"{method} {path.split('?')[0]}: {e}") from e
        try:
            return json.loads(data) if data.strip() else None
        except ValueError as e:
            raise JellyfinError(f"{method} {path.split('?')[0]}: the answer is not JSON", 200) from e

    def public_info(self) -> dict[str, Any]:
        """Server name and version. Needs no key, so it tells 'unreachable' apart from 'bad key'."""
        return cast(dict[str, Any], self._call("GET", "/System/Info/Public", auth=False))

    def info(self) -> dict[str, Any]:
        """Needs a valid key."""
        return cast(dict[str, Any], self._call("GET", "/System/Info"))

    def users(self) -> list[dict[str, Any]]:
        """Every account, with its Policy (IsAdministrator)."""
        return cast(list[dict[str, Any]], self._call("GET", "/Users"))

    def create_user(self, name: str, password: str) -> dict[str, Any]:
        """POST /Users/New. A name that exists in any case is HTTP 400."""
        body = json.dumps({"Name": name, "Password": password}).encode()
        return cast(dict[str, Any], self._call("POST", "/Users/New", body))

    def update_policy(self, user_id: str, changes: dict[str, Any]) -> None:
        """Change these fields of the account's policy (the lockout, a template user's settings). GET-modify-POST:
        the policy POST needs the whole policy back, so fields not in `changes` keep their value."""
        uid = quote(user_id, safe="")
        policy = dict(cast(dict[str, Any], self._call("GET", f"/Users/{uid}")).get("Policy") or {})
        if not policy:
            raise JellyfinError("GET /Users/{id}: no policy in the answer", 200)
        self._call("POST", f"/Users/{uid}/Policy", json.dumps(policy | changes).encode())

    def delete_user(self, user_id: str) -> None:
        """DELETE /Users/{id}: only for an account this app just made and could not set up."""
        self._call("DELETE", f"/Users/{quote(user_id, safe='')}")

    def set_picture(self, user_id: str, image: bytes, content_type: str) -> None:
        """The account's profile picture. Jellyfin 12.4 wants the image BASE64-encoded as the body, with the
        image's own content type (raw bytes give HTTP 500). POST /UserImage?userId= is the documented route."""
        self._call("POST", f"/UserImage?userId={quote(user_id, safe='')}", base64.b64encode(image), content_type)
