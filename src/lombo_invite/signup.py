"""The signup: check, spend the code, make the Jellyfin account, set the picture.

One use of the code is taken before any account is made, so a link never makes more accounts than it has uses,
and it is given back if the account could not be made. A timeout or an error can arrive after Jellyfin made the
account: the user list is read once more before the use is given back. Steps and reasons: docs/architecture.md.
"""

import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from . import core, notify
from .avatars import Avatar
from .config import Config
from .jellyfin import Jellyfin, JellyfinError
from .store import Store

ALERT_GAP = 600.0  # seconds: at most one failure alert this often, so a Jellyfin outage is one message


@dataclass(frozen=True)
class Joined:
    name: str
    user_id: str
    picture_set: bool
    policy_set: bool  # the lockout and the template user's policy (True when there was nothing to set)


def log(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


class Alerts:
    """Webhook messages about failed signups, at most one per ALERT_GAP. Never raises."""

    def __init__(self, url: str | None, clock: Callable[[], float] = time.monotonic):
        self.url = url
        self.clock = clock
        self.last: float | None = None
        self.lock = threading.Lock()

    def send(self, text: str) -> None:
        if not self.url:
            return
        with self.lock:
            now = self.clock()
            if self.last is not None and now - self.last < ALERT_GAP:
                return
            self.last = now
        try:
            notify.send(self.url, text)
        except notify.NotifyError as e:
            log(f"[FAIL] alert: {e}")


def redeem(
    cfg: Config,
    store: Store,
    jf: Jellyfin,
    alerts: Alerts,
    pictures: list[Avatar],
    code: str,
    name: str,
    pin: str,
    avatar_id: str | None,
) -> Joined:
    """Make the account. Raises core.Refused (show the text) or JellyfinError (Jellyfin trouble)."""
    name = name.strip()
    core.check_name(name)
    core.check_pin(pin, cfg.pin_min_length, cfg.pin_digits_only)
    picture = next((a for a in pictures if a.id == avatar_id), None)
    if avatar_id is not None and picture is None:
        raise core.Refused("Pick one of the pictures shown.", "avatar")
    if not store.claim(code, time.time()):
        raise core.Refused(core.BAD_LINK, "code")
    try:
        users = jf.users()
        admins = [u.get("Name") or "" for u in users if (u.get("Policy") or {}).get("IsAdministrator")]
        core.check_name(name, admins, [u.get("Name") or "" for u in users])
        template = None
        if cfg.template_user:
            found = next((u for u in users if (u.get("Name") or "").casefold() == cfg.template_user.casefold()), None)
            if found is None:  # never fall back to Jellyfin's wide-open defaults
                raise JellyfinError(f"the template user {cfg.template_user!r} is not on the server")
            template = found.get("Policy") or {}
        before = {str(u.get("Id")) for u in users}
        try:
            user = jf.create_user(name, pin)
        except JellyfinError as e:
            if e.status == 400:  # lost a race for the same name
                raise core.Refused(core.TAKEN, "name") from e
            made = _made_anyway(jf, name, before)  # no answer, or an error: Jellyfin may have made it anyway
            if made is None:
                raise
            user = made
    except BaseException as e:
        store.release(code)
        if isinstance(e, JellyfinError):
            alerts.send(f"A signup through an invite failed: Jellyfin answered {e}. The link still works.")
        raise
    user_id = str(user["Id"])
    store.mark_used(code, name, user_id, time.time())
    # From here the account exists: nothing below may fail the signup.
    policy_set = True
    changes = core.policy_changes(template, cfg.lockout_after)
    if changes:
        try:
            jf.update_policy(user_id, changes)
        except JellyfinError as e:
            policy_set = False
            log(f"[warn] policy for a new account: {e}")
            alerts.send(
                f"{name} joined through an invite, but the login lockout and the template user's settings were "
                f"not set ({e}). Set them in Jellyfin: Dashboard > Users > {name}."
            )
    picture_set = False
    if picture is not None:
        try:
            jf.set_picture(user_id, picture.path.read_bytes(), picture.content_type)
            picture_set = True
        except (JellyfinError, OSError) as e:
            log(f"[warn] picture for a new account: {e}")
            alerts.send(f"{name} joined through an invite, but the profile picture was not set ({e}).")
    log(f"[ ok ] a new account joined through invite {code[:3]}...")
    return Joined(name, user_id, picture_set, policy_set)


def _made_anyway(jf: Jellyfin, name: str, before: set[str]) -> dict[str, object] | None:
    try:
        made = core.made_anyway(name, before, jf.users())
    except JellyfinError:
        return None  # the lookup failed too: the caller gives the code back and raises the first error
    if made is not None:
        log("[warn] POST /Users/New failed or never answered, but the account was made; carrying on")
    return made
