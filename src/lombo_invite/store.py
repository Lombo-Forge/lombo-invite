"""The invite codes, in one SQLite file. Every call opens its own connection, so the server's threads and
the CLI can use the file at the same time; `claim` is a single UPDATE, so a code is spent at most once."""

import secrets
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import core

SCHEMA = """
CREATE TABLE IF NOT EXISTS invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    used_at REAL,
    used_name TEXT,
    used_user_id TEXT
)
"""


@dataclass(frozen=True)
class Invite:
    id: int
    code: str
    days: int
    expires_at: float


class Store:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def _write(self, sql: str, args: tuple[Any, ...]) -> sqlite3.Cursor:
        with closing(self._connect()) as db, db:
            return db.execute(sql, args)

    def _rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with closing(self._connect()) as db:
            return [dict(r) for r in db.execute(sql, args).fetchall()]

    def create(self, note: str, days: int, now: float) -> Invite:
        days = core.clamp_days(days)
        code = secrets.token_urlsafe(12)  # 96 random bits, 16 URL-safe characters
        cur = self._write(
            "INSERT INTO invites(code, note, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (code, " ".join(note.split())[:80], now, now + days * 86400),
        )
        return Invite(int(cur.lastrowid or 0), code, days, now + days * 86400)

    def listing(self, now: float, limit: int = 100) -> list[dict[str, Any]]:
        """Newest first; each row with its status. The code only while the invite is open."""
        out = []
        for r in self._rows("SELECT * FROM invites ORDER BY id DESC LIMIT ?", (limit,)):
            state = core.status(r, now)
            out.append(
                {
                    "id": r["id"],
                    "note": r["note"],
                    "status": state,
                    "created_at": r["created_at"],
                    "expires_at": r["expires_at"],
                    "used_at": r["used_at"],
                    "used_name": r["used_name"],
                    "code": r["code"] if state == "open" else None,
                }
            )
        return out

    def count_open(self, now: float) -> int:
        rows = self._rows(
            "SELECT COUNT(*) AS n FROM invites WHERE used_at IS NULL AND revoked = 0 AND expires_at > ?", (now,)
        )
        return int(rows[0]["n"])

    def revoke(self, invite_id: int, now: float) -> bool:
        """True if an open invite was revoked."""
        cur = self._write(
            "UPDATE invites SET revoked = 1 WHERE id = ? AND used_at IS NULL AND revoked = 0 AND expires_at > ?",
            (invite_id, now),
        )
        return cur.rowcount > 0

    def is_open(self, code: str, now: float) -> bool:
        rows = self._rows("SELECT * FROM invites WHERE code = ?", (code,))
        return bool(rows) and core.status(rows[0], now) == "open"

    def claim(self, code: str, now: float) -> bool:
        """Spend the code. True for exactly one caller, and only while it is open."""
        cur = self._write(
            "UPDATE invites SET used_at = ? WHERE code = ? AND used_at IS NULL AND revoked = 0 AND expires_at > ?",
            (now, code, now),
        )
        return cur.rowcount == 1

    def release(self, code: str) -> None:
        """Give a spent code back (the account could not be made)."""
        self._write("UPDATE invites SET used_at = NULL, used_name = NULL, used_user_id = NULL WHERE code = ?", (code,))

    def mark_used(self, code: str, name: str, user_id: str) -> None:
        self._write("UPDATE invites SET used_name = ?, used_user_id = ? WHERE code = ?", (name, user_id, code))

    def used_user_id(self, code: str) -> str | None:
        rows = self._rows("SELECT used_user_id FROM invites WHERE code = ?", (code,))
        return rows[0]["used_user_id"] if rows else None
