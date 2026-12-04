"""The rules. Pure: no network, no disk, no clock, no randomness, so tests need no fakes.

The name rule, the PIN rule, an invite's status, and "did Jellyfin make the account after all".
"""

import re
from itertools import pairwise
from typing import Any

NAME_RE = re.compile(r"[A-Za-z0-9]{3,24}")
RESERVED = frozenset({"admin", "administrator", "root", "jellyfin", "guest", "system", "support"})
MAX_DAYS = 30
MAX_PIN_DIGITS = 12
MAX_PASSWORD = 64

NAME_RULE = "Use letters and digits only (no spaces), 3 to 24 characters."
TAKEN = "That name is taken."
WEAK = "Come on, make it harder than that."
BAD_LINK = "This invite link isn't valid any more. Ask for a new one."


class Refused(ValueError):
    """Text to show the person on the join page. `field` is "name", "pin" or "code"."""

    def __init__(self, text: str, field: str):
        super().__init__(text)
        self.field = field


def fold(name: str) -> str:
    """Case and look-alike folding: 'Sarn' and 'Sam', '1ena' and 'Lena' fold to the same text."""
    s = (name or "").lower()
    s = s.replace("rn", "m").replace("vv", "w")
    return s.translate(str.maketrans("01i5", "olls"))


def check_name(
    name: str, admin_names: list[str] | tuple[str, ...] = (), existing: list[str] | tuple[str, ...] = ()
) -> None:
    """Raise Refused when a new name won't do. `existing`: names already used (any case); a look-alike of one
    of them, of a reserved word or of an admin's name is refused too."""
    if not NAME_RE.fullmatch(name or ""):
        raise Refused(NAME_RULE, "name")
    blocked = set(RESERVED) | {(n or "").lower() for n in (*admin_names, *existing) if n}
    if name.lower() in blocked or fold(name) in {fold(n) for n in blocked}:
        raise Refused(TAKEN, "name")


def weak(pin: str) -> bool:
    """One character repeated (111111, aaaaaa), or digits in a run up or down by one (123456, 654321).
    Patterns such as 121212 are allowed on purpose."""
    if len(set(pin)) <= 1:
        return True
    if not (pin.isascii() and pin.isdigit()):
        return False
    steps = {int(b) - int(a) for a, b in pairwise(pin)}
    return steps in ({1}, {-1})


def check_pin(pin: str, min_length: int, digits_only: bool) -> None:
    """Raise Refused with the text to show when a PIN won't do."""
    word = "PIN" if digits_only else "password"
    longest = MAX_PIN_DIGITS if digits_only else MAX_PASSWORD
    if digits_only and not (pin.isascii() and pin.isdigit()):
        raise Refused("A PIN is digits only.", "pin")
    if not pin.isprintable():
        raise Refused("A password can't hold control characters.", "pin")
    if len(pin) < min_length:
        raise Refused(f"A {word} is at least {min_length} characters long.", "pin")
    if len(pin) > longest:
        raise Refused(f"A {word} is at most {longest} characters long.", "pin")
    if weak(pin):
        raise Refused(WEAK, "pin")


def clamp_days(days: int) -> int:
    return max(1, min(MAX_DAYS, int(days)))


def status(row: dict[str, Any], now: float) -> str:
    """'used', 'revoked', 'expired' or 'open', in that order."""
    if row.get("used_at"):
        return "used"
    if row.get("revoked"):
        return "revoked"
    return "expired" if row["expires_at"] <= now else "open"


def made_anyway(name: str, before_ids: set[str], users: list[dict[str, Any]]) -> dict[str, Any] | None:
    """After a timeout on POST /Users/New: the user with this name that was not in the list read before the
    POST (so it is the one we just asked for), else None."""
    for u in users:
        if (u.get("Name") or "").casefold() == name.casefold() and u.get("Id") not in before_ids:
            return u
    return None
