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
            if template.get("IsAdministrator"):  # its other rights (deleting media, ...) would go to strangers
                raise JellyfinError(f"the template user {cfg.template_user!r} is an administrator")
        before = {str(u.get("Id")) for u in users}
        anyway = False
        try:
            user = jf.create_user(name, pin)
        except JellyfinError as e:
            if e.status == 400:  # lost a race for the same name
                raise core.Refused(core.TAKEN, "name") from e
            made = _made_anyway(jf, name, before)  # no answer, or an error: Jellyfin may have made it anyway
            if made is None:
                raise
            user, anyway = made, True
    except BaseException as e:
        store.release(code)
        if isinstance(e, JellyfinError):
            alerts.send(f"A signup through an invite failed: Jellyfin answered {e}. The link still works.")
        raise
    user_id = str(user["Id"])
    changes = core.policy_changes(template, cfg.lockout_after)
    if changes:
        try:
            jf.update_policy(user_id, changes)
        except JellyfinError as e:
            # never leave an account with Jellyfin's open defaults
            _undo(jf, store, alerts, code, name, user_id, e, anyway)
            raise
    store.mark_used(code, name, user_id, time.time())
    # From here the account exists and is set up: nothing below may fail the signup.
    picture_set = False
    if anyway:  # Jellyfin answered with an error: the account found by name may be someone else's from the same moment
        alerts.send(f"{name} joined through an invite after a Jellyfin error. Check that {name} can sign in.")
    elif picture is not None:
        try:
            jf.set_picture(user_id, picture.path.read_bytes(), picture.content_type)
            picture_set = True
        except (JellyfinError, OSError) as e:
            log(f"[warn] picture for a new account: {e}")
            alerts.send(f"{name} joined through an invite, but the profile picture was not set ({e}).")
    log(f"[ ok ] a new account joined through invite {code[:3]}...")
    return Joined(name, user_id, picture_set)


def _undo(
    jf: Jellyfin, store: Store, alerts: Alerts, code: str, name: str, user_id: str, e: JellyfinError, anyway: bool
) -> None:
    """The policy could not be set: remove the new account and give the use back. If the removal fails too, the
    use stays spent and the admin is told to remove the account. An account found by "made anyway" may be
    somebody else's, so it is never removed here."""
    try:
        if anyway:
            raise JellyfinError("not removed: found after a Jellyfin error, it may be somebody else's")
        jf.delete_user(user_id)
    except JellyfinError as e2:
        store.mark_used(code, name, user_id, time.time())
        log(f"[FAIL] policy for a new account: {e}; removing it: {e2}")
        alerts.send(
            f"{name} was made through an invite, but its permissions were not set ({e}) and it could not be "
            f"removed ({e2}). It has Jellyfin's defaults: remove it in Dashboard > Users > {name}."
        )
        return
    store.release(code)
    log(f"[warn] policy for a new account: {e}; the account was removed and the link still works")
    alerts.send(f"A signup through an invite was undone: the new account's permissions could not be set ({e}).")


def _made_anyway(jf: Jellyfin, name: str, before: set[str]) -> dict[str, object] | None:
    try:
        made = core.made_anyway(name, before, jf.users())
    except JellyfinError:
        return None  # the lookup failed too: the caller gives the code back and raises the first error
    if made is not None:
        log("[warn] POST /Users/New failed or never answered, but the account was made; carrying on")
    return made
