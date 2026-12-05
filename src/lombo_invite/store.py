"""The invite codes, in one SQLite file. Every call opens its own connection, so the server's threads and
the CLI can use the file at the same time. An invite has `uses` (1 to core.MAX_USES); `claim` takes one with a
single UPDATE that only matches while one is left, so N signups at once never get past the limit."""

import os
import secrets
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import core

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    uses INTEGER NOT NULL DEFAULT 1,
    uses_left INTEGER NOT NULL DEFAULT 1
)""",
    """CREATE TABLE IF NOT EXISTS joins (
    invite_id INTEGER NOT NULL REFERENCES invites(id),
    name TEXT NOT NULL,
    user_id TEXT NOT NULL,
    joined_at REAL NOT NULL
)""",
    "CREATE INDEX IF NOT EXISTS joins_invite ON joins(invite_id)",
)
# Each invite with `used`: how many accounts it made. Made after a migration, so it sees the new columns.
VIEW = """CREATE VIEW IF NOT EXISTS invite_rows AS
SELECT *, (SELECT COUNT(*) FROM joins WHERE joins.invite_id = invites.id) AS used FROM invites"""
# A database from before reusable links: one use each, and the account that used it in the invites row.
MIGRATE = (
    "ALTER TABLE invites ADD COLUMN uses INTEGER NOT NULL DEFAULT 1",
    "ALTER TABLE invites ADD COLUMN uses_left INTEGER NOT NULL DEFAULT 1",
    "UPDATE invites SET uses_left = 0 WHERE used_at IS NOT NULL",
    "INSERT INTO joins(invite_id, name, user_id, joined_at) SELECT id, COALESCE(used_name, ''), "
    "COALESCE(used_user_id, ''), used_at FROM invites WHERE used_at IS NOT NULL",
)


@dataclass(frozen=True)
class Invite:
    id: int
    code: str
    days: int
    uses: int
    expires_at: float


class Store:
    def __init__(self, path: str):
        self.path = path
        folder = Path(path).parent
        if not folder.exists():
            folder.mkdir(mode=0o700, parents=True)
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))  # the mode only applies when the file is new
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")  # one migration at a time if the CLI and the server start together
            columns = {r["name"] for r in db.execute("PRAGMA table_info(invites)")}
            for sql in SCHEMA:
                db.execute(sql)
            if columns and "uses" not in columns:
                for sql in MIGRATE:
                    db.execute(sql)
            db.execute(VIEW)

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

    def add(self, code: str, note: str, days: int, uses: int, now: float) -> Invite | None:
        """Store an invite with this code; None when the code is already there."""
        try:
            cur = self._write(
                "INSERT INTO invites(code, note, created_at, expires_at, uses, uses_left) VALUES (?, ?, ?, ?, ?, ?)",
                (code, " ".join(note.split())[:80], now, now + days * 86400, uses, uses),
            )
        except sqlite3.IntegrityError:
            return None
        return Invite(int(cur.lastrowid or 0), code, days, uses, now + days * 86400)

    def create(self, note: str, days: int, now: float, uses: int = 1) -> Invite:
        while True:  # a second round only on a 96-bit collision
            inv = self.add(secrets.token_urlsafe(12), note, core.clamp_days(days), uses, now)  # 16 characters
            if inv is not None:
                return inv

    def import_codes(
        self, entries: list[tuple[str, int, int, str]], now: float
    ) -> tuple[list[tuple[int, Invite]], list[tuple[int, str]]]:
        """Add your own codes: (code, days, uses, note) each. Returns (index, Invite) for each one added and
        (index, why) for each one refused; indexes count from 1."""
        added: list[tuple[int, Invite]] = []
        refused: list[tuple[int, str]] = []
        for i, (code, days, uses, note) in enumerate(entries, 1):
            why = core.check_import(code, days, uses)
            inv = None if why else self.add(code, note, days, uses, now)
            if inv is not None:
                added.append((i, inv))
            else:
                refused.append((i, why or "that code is already there"))
        return added, refused

    def listing(self, now: float, limit: int = 100) -> list[dict[str, Any]]:
        """Newest first; each row with its status and who joined. The code only while the invite is open."""
        rows = self._rows("SELECT * FROM invite_rows ORDER BY id DESC LIMIT ?", (limit,))
        names: dict[int, list[str]] = {}
        last: dict[int, float] = {}
        for j in self._rows(
            "SELECT invite_id, name, joined_at FROM joins WHERE invite_id >= ? ORDER BY joined_at",
            (min((r["id"] for r in rows), default=0),),
        ):
            names.setdefault(j["invite_id"], []).append(j["name"])
            last[j["invite_id"]] = j["joined_at"]
        out = []
        for r in rows:
            state = core.status(r, now)
            out.append(
                {
                    "id": r["id"],
                    "note": r["note"],
                    "status": state,
                    "created_at": r["created_at"],
                    "expires_at": r["expires_at"],
                    "uses": r["uses"],
                    "used": r["used"],
                    "names": names.get(r["id"], []),
                    "used_at": last.get(r["id"]),
                    "code": r["code"] if state == "open" else None,
                }
            )
        return out

    def count_open(self, now: float) -> int:
        rows = self._rows(
            "SELECT COUNT(*) AS n FROM invite_rows WHERE revoked = 0 AND expires_at > ? AND used < uses", (now,)
        )
        return int(rows[0]["n"])

    def revoke(self, invite_id: int, now: float) -> bool:
        """True if an open invite was revoked. A signup in flight does not stop it; its use is not given back."""
        cur = self._write(
            "UPDATE invites SET revoked = 1 WHERE id = ? AND revoked = 0 AND expires_at > ? "
            "AND id IN (SELECT id FROM invite_rows WHERE used < uses)",
            (invite_id, now),
        )
        return cur.rowcount > 0

    def is_open(self, code: str, now: float) -> bool:
        rows = self._rows("SELECT * FROM invite_rows WHERE code = ?", (code,))
        return bool(rows) and rows[0]["uses_left"] > 0 and core.status(rows[0], now) == "open"

    def uses(self, code: str) -> int:
        rows = self._rows("SELECT uses FROM invites WHERE code = ?", (code,))
        return int(rows[0]["uses"]) if rows else 0

    def claim(self, code: str, now: float) -> bool:
        """Take one use. True while one is left and the invite is open; one UPDATE, so never more than `uses`."""
        cur = self._write(
            "UPDATE invites SET uses_left = uses_left - 1 "
            "WHERE code = ? AND uses_left > 0 AND revoked = 0 AND expires_at > ?",
            (code, now),
        )
        return cur.rowcount == 1

    def release(self, code: str) -> None:
        """Give a use back (the account could not be made). Never on a revoked invite."""
        self._write(
            "UPDATE invites SET uses_left = uses_left + 1 WHERE code = ? AND revoked = 0 AND uses_left < uses", (code,)
        )

    def mark_used(self, code: str, name: str, user_id: str, now: float) -> None:
        self._write(
            "INSERT INTO joins(invite_id, name, user_id, joined_at) SELECT id, ?, ?, ? FROM invites WHERE code = ?",
            (name, user_id, now, code),
        )

    def user_ids(self, code: str) -> list[str]:
        rows = self._rows(
            "SELECT user_id FROM joins WHERE invite_id = (SELECT id FROM invites WHERE code = ?) ORDER BY joined_at",
            (code,),
        )
        return [r["user_id"] for r in rows]
