"""The invite codes: create, list, expire, revoke, spend once, give back."""

import os
import sqlite3
import stat
import threading
from contextlib import closing

import pytest

from lombo_invite.store import Store

NOW = 1_800_000_000.0


def test_create_lists_it_open_with_its_code(store):
    inv = store.create("  Pat   from work ", 7, NOW)
    row = store.listing(NOW)[0]
    assert row["status"] == "open"
    assert row["note"] == "Pat from work"
    assert row["code"] == inv.code
    assert inv.expires_at == NOW + 7 * 86400
    assert len(inv.code) == 16


def test_days_are_clamped_and_codes_differ(store):
    a, b = store.create("", 999, NOW), store.create("", 0, NOW)
    assert (a.days, b.days) == (30, 1)
    assert a.code != b.code


def test_expired_and_revoked_links_do_not_work_and_show_no_code(store):
    inv = store.create("", 1, NOW)
    later = NOW + 86400
    assert not store.is_open(inv.code, later)
    assert store.listing(later)[0]["status"] == "expired"
    assert store.listing(later)[0]["code"] is None
    assert store.revoke(inv.id, later) is False  # an expired invite is not "open" to revoke
    fresh = store.create("", 7, NOW)
    assert store.revoke(fresh.id, NOW) is True
    assert store.revoke(fresh.id, NOW) is False
    assert not store.is_open(fresh.code, NOW)
    assert store.listing(NOW)[0]["status"] == "revoked"
    assert not store.is_open("nonsense", NOW)


def test_a_code_is_claimed_once_and_can_be_given_back(store):
    inv = store.create("", 7, NOW)
    assert store.claim(inv.code, NOW) is True
    assert store.claim(inv.code, NOW) is False
    assert not store.is_open(inv.code, NOW)
    store.release(inv.code)
    assert store.is_open(inv.code, NOW)
    assert store.claim(inv.code, NOW) is True


def test_claim_refuses_expired_and_revoked(store):
    a, b = store.create("", 1, NOW), store.create("", 7, NOW)
    store.revoke(b.id, NOW)
    assert not store.claim(a.code, NOW + 86400)
    assert not store.claim(b.code, NOW)


def test_mark_used_records_who(store):
    inv = store.create("", 7, NOW)
    store.claim(inv.code, NOW)
    store.mark_used(inv.code, "Pat42", "n100", NOW + 5)
    row = store.listing(NOW)[0]
    assert row["status"] == "used"
    assert (row["used"], row["uses"], row["names"], row["used_at"]) == (1, 1, ["Pat42"], NOW + 5)
    assert store.user_ids(inv.code) == ["n100"]
    assert store.user_ids("nope") == []


def test_many_threads_claim_one_code_once(tmp_path):
    s = Store(str(tmp_path / "sub" / "x.db"))  # the folder is made
    inv = s.create("", 7, NOW)
    wins = []
    threads = [threading.Thread(target=lambda: wins.append(s.claim(inv.code, NOW))) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wins.count(True) == 1


def test_count_open(store):
    store.create("", 7, NOW)
    store.revoke(store.create("", 7, NOW).id, NOW)
    assert store.count_open(NOW) == 1


def test_revoke_works_while_a_signup_is_in_flight_and_release_never_reopens_it(store):
    inv = store.create("", 7, NOW)
    assert store.claim(inv.code, NOW)  # a signup is waiting on Jellyfin
    assert store.revoke(inv.id, NOW) is True
    store.release(inv.code)  # the signup failed and gives its use back
    assert not store.is_open(inv.code, NOW)
    assert not store.claim(inv.code, NOW)
    assert store.listing(NOW)[0]["status"] == "revoked"


def test_a_fully_used_invite_cannot_be_revoked(store):
    inv = store.create("", 7, NOW)
    store.claim(inv.code, NOW)
    store.mark_used(inv.code, "Pat42", "n1", NOW)
    assert store.revoke(inv.id, NOW) is False
    assert store.listing(NOW)[0]["status"] == "used"


def test_a_link_with_uses_takes_that_many_and_gives_back_failures(store):
    inv = store.create("family", 7, NOW, uses=3)
    assert inv.uses == 3
    assert [store.claim(inv.code, NOW) for _ in range(4)] == [True, True, True, False]
    store.release(inv.code)
    assert store.is_open(inv.code, NOW)
    assert store.claim(inv.code, NOW)
    store.release(inv.code)
    store.release(inv.code)
    store.release(inv.code)
    store.release(inv.code)  # never more than `uses` back
    assert [store.claim(inv.code, NOW) for _ in range(4)] == [True, True, True, False]
    for i in range(3):
        store.mark_used(inv.code, f"Pat{i}", f"n{i}", NOW + i)
    row = store.listing(NOW)[0]
    assert (row["status"], row["used"], row["uses"], row["names"]) == ("used", 3, 3, ["Pat0", "Pat1", "Pat2"])
    assert store.uses(inv.code) == 3
    assert store.uses("nope") == 0


def test_many_threads_never_get_past_the_uses(tmp_path):
    s = Store(str(tmp_path / "x.db"))
    inv = s.create("", 7, NOW, uses=3)
    wins = []
    threads = [threading.Thread(target=lambda: wins.append(s.claim(inv.code, NOW))) for _ in range(24)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert wins.count(True) == 3


def test_import_adds_good_codes_and_says_why_others_are_refused(store):
    added, refused = store.import_codes(
        [
            ("Family-Link-2026", 14, 5, "family"),
            ("short", 7, 1, ""),
            ("Family-Link-2026", 7, 1, "again"),
            ("zzzzzzzzzzzzzzzz", 7, 1, ""),
            ("Another_code_99", 7, 1, ""),
        ],
        NOW,
    )
    assert [(i, inv.code, inv.days, inv.uses) for i, inv in added] == [
        (1, "Family-Link-2026", 14, 5),
        (5, "Another_code_99", 7, 1),
    ]
    assert [i for i, _ in refused] == [2, 3, 4]
    assert "already there" in refused[1][1]
    assert store.is_open("Family-Link-2026", NOW)


def test_the_database_file_is_private(tmp_path):
    path = tmp_path / "new" / "deeper" / "invites.db"
    Store(str(path))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    for f in path.parent.iterdir():  # the journal SQLite may leave beside it
        assert stat.S_IMODE(f.stat().st_mode) & 0o077 == 0


def test_an_existing_file_keeps_its_mode(tmp_path):
    path = tmp_path / "invites.db"
    path.touch()
    os.chmod(path, 0o640)
    Store(str(path))
    assert stat.S_IMODE(path.stat().st_mode) == 0o640


OLD_SCHEMA = """
CREATE TABLE invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE, note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL, expires_at REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0,
    used_at REAL, used_name TEXT, used_user_id TEXT
);
INSERT INTO invites VALUES (1, 'opencode0000001', 'open one', 1, 1900000000, 0, NULL, NULL, NULL);
INSERT INTO invites VALUES (2, 'usedcode0000002', 'used one', 1, 1900000000, 0, 1700000000, 'Pat42', 'n1');
INSERT INTO invites VALUES (3, 'revoked00000003', 'revoked', 1, 1900000000, 1, NULL, NULL, NULL);
INSERT INTO invites VALUES (4, 'spentcode000004', 'crashed', 1, 1900000000, 0, 1700000000, NULL, NULL);
"""


@pytest.mark.parametrize("opens", [1, 2])
def test_an_old_database_is_migrated_without_losing_rows(tmp_path, opens):
    path = str(tmp_path / "old.db")
    with closing(sqlite3.connect(path)) as db:
        db.executescript(OLD_SCHEMA)
    for _ in range(opens):  # a second start changes nothing
        s = Store(path)
    rows = {r["id"]: r for r in s.listing(NOW)}
    assert len(rows) == 4
    assert (rows[1]["status"], rows[1]["note"], rows[1]["uses"], rows[1]["used"]) == ("open", "open one", 1, 0)
    assert (rows[2]["status"], rows[2]["names"], rows[2]["used_at"]) == ("used", ["Pat42"], 1700000000)
    assert rows[3]["status"] == "revoked"
    assert rows[4]["status"] == "used"  # spent before a crash: stays spent, as before
    assert s.is_open("opencode0000001", NOW)
    assert not s.is_open("usedcode0000002", NOW)
    assert s.user_ids("usedcode0000002") == ["n1"]
    assert s.claim("opencode0000001", NOW)
    assert not s.claim("opencode0000001", NOW)
    assert s.create("new", 7, NOW, uses=2).uses == 2
