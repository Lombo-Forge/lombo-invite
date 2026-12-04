"""The invite codes: create, list, expire, revoke, spend once, give back."""

import threading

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
    store.mark_used(inv.code, "Pat42", "n100")
    row = store.listing(NOW)[0]
    assert row["status"] == "used"
    assert row["used_name"] == "Pat42"
    assert store.used_user_id(inv.code) == "n100"
    assert store.used_user_id("nope") is None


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
