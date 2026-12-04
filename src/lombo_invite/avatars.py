"""The pictures a friend can pick. A folder of PNG or JPEG files: the file name (without the extension) is the
picture's id, and its label is made from that ("03-ember-ring" shows as "Ember ring"). Without AVATAR_DIR the
built-in set in this package is used (made by scripts/make-avatars.py)."""

import base64
import re
from dataclasses import dataclass
from pathlib import Path

BUILT_IN = Path(__file__).parent / "avatars"
TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
MAX_BYTES = 512 * 1024  # bigger files are skipped: every picture is sent inline with the page's first answer
MAX_COUNT = 48
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


@dataclass(frozen=True)
class Avatar:
    id: str
    name: str
    path: Path
    content_type: str


def label(stem: str) -> str:
    words = re.sub(r"^\d+[-_ ]*", "", stem).replace("_", " ").replace("-", " ").split()
    return " ".join(words).capitalize() or stem


def scan(folder: str | None) -> tuple[list[Avatar], list[str]]:
    """(the pictures, why some files were skipped). Sorted by file name; never raises."""
    root = Path(folder) if folder else BUILT_IN
    found: list[Avatar] = []
    skipped: list[str] = []
    try:
        files = sorted(p for p in root.iterdir() if p.suffix.lower() in TYPES)
    except OSError as e:
        return [], [f"{root}: {e.strerror or e}"]
    for p in files:
        if not ID_RE.fullmatch(p.stem):
            skipped.append(f"{p.name}: use letters, digits, - and _ in the file name")
        elif not p.is_file():
            skipped.append(f"{p.name}: not a file")
        elif p.stat().st_size > MAX_BYTES:
            skipped.append(f"{p.name}: larger than {MAX_BYTES // 1024} KB")
        elif len(found) >= MAX_COUNT:
            skipped.append(f"{p.name}: more than {MAX_COUNT} pictures")
        elif any(a.id == p.stem for a in found):
            skipped.append(f"{p.name}: another file has the same name")
        else:
            found.append(Avatar(p.stem, label(p.stem), p, TYPES[p.suffix.lower()]))
    return found, skipped


def find(avatars: list[Avatar], avatar_id: str | None) -> Avatar | None:
    return next((a for a in avatars if a.id == avatar_id), None)


def data_uri(a: Avatar) -> str:
    return f"data:{a.content_type};base64," + base64.b64encode(a.path.read_bytes()).decode()
