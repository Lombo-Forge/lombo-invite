"""The rules. Pure: no network, no disk, no clock, no randomness, so tests need no fakes.

The name rule, the PIN rule, an invite's status, the import format, the policy copied from a template user,
and "did Jellyfin make the account after all".
"""

import re
from itertools import pairwise
from typing import Any

NAME_RE = re.compile(r"[A-Za-z0-9]{3,24}")
RESERVED = frozenset({"admin", "administrator", "root", "jellyfin", "guest", "system", "support"})
MAX_DAYS = 30
MAX_PIN_DIGITS = 12
MAX_PASSWORD = 64
MAX_USES = 1000
MIN_IMPORTED_CODE = 12
CODE_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
# Policy fields a new account keeps from Jellyfin, never copied from the template user.
KEEP_OWN = frozenset(
    {
        "IsAdministrator",
        "IsHidden",
        "IsDisabled",
        "LoginAttemptsBeforeLockout",
        "InvalidLoginAttemptCount",
        "AuthenticationProviderId",
        "PasswordResetProviderId",
    }
)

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
    """Case and look-alike folding: 'Sarn' and 'Sam', '1ena' and 'Lena', '8ob' and 'Bob' fold to the same text."""
    s = (name or "").lower()
    s = s.replace("rn", "m").replace("vv", "w")
    return s.translate(str.maketrans("01i58", "ollsb"))


def check_name(
    name: str, admin_names: list[str] | tuple[str, ...] = (), existing: list[str] | tuple[str, ...] = ()
) -> None:
    """Raise Refused when a new name won't do. `existing`: names already used (any case); a look-alike of one
    of them or of an admin's name is refused too, and so is a name that starts with a reserved word ('admin1')."""
    if not NAME_RE.fullmatch(name or ""):
        raise Refused(NAME_RULE, "name")
    blocked = {(n or "").lower() for n in (*admin_names, *existing) if n}
    if any(fold(name).startswith(fold(w)) for w in RESERVED):
        raise Refused(TAKEN, "name")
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
    """'used' (every use joined), 'revoked', 'expired' or 'open', in that order. `row` needs `used` (accounts made
    through it), `uses`, `revoked` and `expires_at`."""
    if row["used"] >= row["uses"]:
        return "used"
    if row.get("revoked"):
        return "revoked"
    return "expired" if row["expires_at"] <= now else "open"


def made_anyway(name: str, before_ids: set[str], users: list[dict[str, Any]]) -> dict[str, Any] | None:
    """After POST /Users/New failed or never answered: the user with this name that was not in the list read
    before the POST (so it is the one we just asked for), else None."""
    for u in users:
        if (u.get("Name") or "").casefold() == name.casefold() and u.get("Id") not in before_ids:
            return u
    return None


def check_import(code: str, days: int, uses: int) -> str | None:
    """Why an imported invite is refused, or None. Imported codes are held to a longer minimum than the shape
    the page accepts, and obvious ones (one character repeated, a run of digits) are refused."""
    if not CODE_RE.fullmatch(code):
        return "the code must be 8 to 64 letters, digits, - or _"
    if len(code) < MIN_IMPORTED_CODE:
        return f"the code is shorter than {MIN_IMPORTED_CODE} characters"
    if weak(code):
        return "the code is too easy to guess"
    if not 1 <= days <= MAX_DAYS:
        return f"days must be 1 to {MAX_DAYS}"
    if not 1 <= uses <= MAX_USES:
        return f"uses must be 1 to {MAX_USES}"
    return None


def parse_import_line(line: str) -> tuple[str, int, int, str] | None:
    """One line of an import file: `code[,days[,uses[,note]]]` (days 7 and uses 1 when left out; the note may hold
    commas). None for a blank line or a `#` comment. Raises ValueError with the reason for a line that is wrong."""
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    parts = [p.strip() for p in text.split(",", 3)]
    try:
        days = int(parts[1]) if len(parts) > 1 and parts[1] else 7
        uses = int(parts[2]) if len(parts) > 2 and parts[2] else 1
    except ValueError:
        raise ValueError("days and uses must be whole numbers") from None
    return parts[0], days, uses, parts[3] if len(parts) > 3 else ""


def policy_changes(template: dict[str, Any] | None, lockout_after: int) -> dict[str, Any]:
    """The fields to change on a new account's policy: the template user's policy except KEEP_OWN, the lockout
    when it is set, and never administrator. Empty: nothing to change."""
    changes = {k: v for k, v in (template or {}).items() if k not in KEEP_OWN}
    if lockout_after:
        changes["LoginAttemptsBeforeLockout"] = lockout_after
    return changes | {"IsAdministrator": False} if changes else {}
