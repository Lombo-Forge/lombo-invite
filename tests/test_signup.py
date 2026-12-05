"""The signup against a fake Jellyfin: spend the code first, give it back on failure, the 'made anyway' check."""

import time

import pytest

from lombo_invite import avatars, core, signup
from lombo_invite.config import from_env
from lombo_invite.jellyfin import JellyfinError

PICS, _ = avatars.scan(None)


def code_of(store):
    return store.create("for Pat", 7, time.time()).code


def redeem(cfg, store, jf, alerts, code, name="Pat42", pin="482915", avatar=None):
    return signup.redeem(cfg, store, jf, alerts, PICS, code, name, pin, avatar)


def is_open(store, code):
    return store.is_open(code, time.time())


def test_signup_makes_the_account_with_the_pin_as_password_and_the_picture(cfg, store, jf, alerts, fake, hook):
    code = code_of(store)
    out = redeem(cfg, store, jf, alerts, code, "Pat42", "482915", PICS[2].id)
    assert out.name == "Pat42"
    assert out.picture_set
    assert fake.created() == ["Pat42"]
    assert fake.passwords[out.user_id] == "482915"
    ctype, raw = fake.images[out.user_id]
    assert ctype == "image/png"
    assert raw == PICS[2].path.read_bytes()
    row = store.listing(time.time())[0]
    assert row["status"] == "used"
    assert row["names"] == ["Pat42"]
    assert store.user_ids(code) == [out.user_id]
    assert hook.messages == []


def test_no_picture_is_fine(cfg, store, jf, alerts, fake):
    out = redeem(cfg, store, jf, alerts, code_of(store))
    assert out.picture_set is False
    assert fake.images == {}


def test_a_link_works_once(cfg, store, jf, alerts, fake):
    code = code_of(store)
    redeem(cfg, store, jf, alerts, code)
    with pytest.raises(core.Refused) as e:
        redeem(cfg, store, jf, alerts, code, name="Other1")
    assert str(e.value) == core.BAD_LINK
    assert e.value.field == "code"
    assert fake.created() == ["Pat42"]


@pytest.mark.parametrize("name", ["Pat Jones", "ab", "pat_j", "a" * 25, "", "Admin", "ROOT"])
def test_bad_names_are_refused_and_keep_the_link(cfg, store, jf, alerts, fake, name):
    code = code_of(store)
    with pytest.raises(core.Refused):
        redeem(cfg, store, jf, alerts, code, name=name)
    assert is_open(store, code)
    assert not fake.created()


@pytest.mark.parametrize("pin", ["123456", "111111", "4829", "48291x", "1" * 13])
def test_bad_pins_are_refused_and_keep_the_link(cfg, store, jf, alerts, fake, pin):
    code = code_of(store)
    with pytest.raises(core.Refused):
        redeem(cfg, store, jf, alerts, code, pin=pin)
    assert is_open(store, code)
    assert not fake.created()


def test_an_unknown_picture_is_refused_and_keeps_the_link(cfg, store, jf, alerts, fake):
    code = code_of(store)
    with pytest.raises(core.Refused) as e:
        redeem(cfg, store, jf, alerts, code, avatar="../../etc/passwd")
    assert e.value.field == "avatar"
    assert is_open(store, code)
    assert not fake.created()


@pytest.mark.parametrize("name", ["sam", "SAM", "Sarn", "B0ss", "boss"])
def test_taken_names_and_lookalikes_keep_the_link(cfg, store, jf, alerts, fake, name):
    code = code_of(store)
    with pytest.raises(core.Refused, match=core.TAKEN):
        redeem(cfg, store, jf, alerts, code, name=name)
    assert is_open(store, code)
    assert not fake.created()


def test_losing_a_race_for_a_name_is_just_taken(cfg, store, jf, alerts, fake, hook):
    fake.create_status = 400
    code = code_of(store)
    with pytest.raises(core.Refused, match=core.TAKEN):
        redeem(cfg, store, jf, alerts, code)
    assert is_open(store, code)
    assert hook.messages == []


def test_jellyfin_down_gives_the_link_back_and_alerts(cfg, store, jf, alerts, fake, hook):
    fake.create_status = 503
    code = code_of(store)
    with pytest.raises(JellyfinError):
        redeem(cfg, store, jf, alerts, code)
    assert is_open(store, code)
    assert len(hook.messages) == 1
    assert "HTTP 503" in hook.messages[0]
    assert "still works" in hook.messages[0]


def test_user_list_unreadable_gives_the_link_back(cfg, store, jf, alerts, fake):
    fake.users_fail_after = 0
    code = code_of(store)
    with pytest.raises(JellyfinError):
        redeem(cfg, store, jf, alerts, code)
    assert is_open(store, code)
    assert not fake.created()


def test_no_answer_after_the_account_was_made_carries_on(cfg, store, jf, alerts, fake, hook):
    fake.drop_after_create = True
    code = code_of(store)
    out = redeem(cfg, store, jf, alerts, code, avatar=PICS[0].id)
    assert out.name == "Pat42"
    assert out.picture_set is False  # found by name after an error: it may be somebody else's, so no picture
    assert fake.created() == ["Pat42"]
    assert store.user_ids(code) == [out.user_id]
    assert not is_open(store, code)
    assert len(hook.messages) == 1
    assert "can sign in" in hook.messages[0]


def test_no_answer_and_no_account_gives_the_link_back(cfg, store, jf, alerts, fake):
    fake.drop_create = True
    code = code_of(store)
    with pytest.raises(JellyfinError) as e:
        redeem(cfg, store, jf, alerts, code)
    assert e.value.status is None
    assert is_open(store, code)


def test_no_answer_and_the_lookup_fails_too_gives_the_link_back(cfg, store, jf, alerts, fake):
    fake.drop_after_create = True
    fake.users_fail_after = 1  # the first list works, the one after the timeout does not
    code = code_of(store)
    with pytest.raises(JellyfinError) as e:
        redeem(cfg, store, jf, alerts, code)
    assert e.value.status is None
    assert is_open(store, code)


def test_a_user_that_was_already_there_is_not_taken_for_ours(cfg, store, jf, alerts, fake, monkeypatch):
    # the second listing shows that name, but with an id from the first listing: not made by this POST
    fake.drop_create = True
    lists = iter([[{"Id": "x1", "Name": "Sam"}], [{"Id": "x1", "Name": "Pat42"}]])
    monkeypatch.setattr(jf, "users", lambda: next(lists))
    code = code_of(store)
    with pytest.raises(JellyfinError):
        redeem(cfg, store, jf, alerts, code)
    assert is_open(store, code)


def test_a_picture_failure_does_not_fail_the_signup_but_alerts(cfg, store, jf, alerts, fake, hook):
    fake.image_status = 500
    out = redeem(cfg, store, jf, alerts, code_of(store), avatar=PICS[1].id)
    assert out.name == "Pat42"
    assert out.picture_set is False
    assert fake.created() == ["Pat42"]
    assert len(hook.messages) == 1
    assert "picture" in hook.messages[0]


def test_an_unexpected_error_gives_the_link_back(cfg, store, jf, alerts, monkeypatch):
    def boom():
        raise RuntimeError("bug")

    monkeypatch.setattr(jf, "users", boom)
    code = code_of(store)
    with pytest.raises(RuntimeError):
        redeem(cfg, store, jf, alerts, code)
    assert is_open(store, code)


def test_alerts_are_spaced_out_and_never_raise(hook):
    t = [0.0]
    a = signup.Alerts(hook.url, clock=lambda: t[0])
    a.send("one")
    a.send("two")
    t[0] = signup.ALERT_GAP
    a.send("three")
    assert hook.messages == ["one", "three"]
    signup.Alerts(None).send("nowhere")  # no webhook: nothing happens
    signup.Alerts("http://127.0.0.1:9/").send("refused")  # a dead webhook is only logged


def _user(fake, name):
    return next(u for u in fake.users if u["Name"] == name)


def test_the_new_account_gets_a_login_lockout_and_keeps_its_other_policy(cfg, store, jf, alerts, fake):
    redeem(cfg, store, jf, alerts, code_of(store))
    policy = _user(fake, "Pat42")["Policy"]
    assert policy == {"IsAdministrator": False, "LoginAttemptsBeforeLockout": 3, "IsDisabled": False}


def test_lockout_zero_leaves_jellyfin_alone(env, store, jf, alerts, fake):
    out = redeem(from_env(env | {"LOMBO_INVITE_LOCKOUT_AFTER": "0"}), store, jf, alerts, code_of(store))
    assert _user(fake, "Pat42")["Policy"]["LoginAttemptsBeforeLockout"] == -1
    assert ("POST", f"/Users/{out.user_id}/Policy") not in fake.calls


def test_a_policy_failure_removes_the_account_and_gives_the_link_back(cfg, store, jf, alerts, fake, hook):
    fake.policy_status = 500
    code = code_of(store)
    with pytest.raises(JellyfinError):
        redeem(cfg, store, jf, alerts, code)
    assert fake.created() == []  # never left with Jellyfin's open defaults
    assert is_open(store, code)
    assert store.user_ids(code) == []
    assert "undone" in hook.messages[0]


def test_a_policy_failure_that_cannot_be_undone_spends_the_use_and_alerts(cfg, store, jf, alerts, fake, hook):
    fake.policy_status = 500
    fake.delete_status = 500
    code = code_of(store)
    with pytest.raises(JellyfinError):
        redeem(cfg, store, jf, alerts, code)
    assert fake.created() == ["Pat42"]
    assert not is_open(store, code)
    assert len(store.user_ids(code)) == 1
    assert "remove it" in hook.messages[0]


def test_a_made_anyway_account_is_never_removed(cfg, store, jf, alerts, fake, hook):
    fake.drop_after_create = True
    fake.policy_status = 500
    code = code_of(store)
    with pytest.raises(JellyfinError):
        redeem(cfg, store, jf, alerts, code)
    assert fake.created() == ["Pat42"]
    assert not any(c[0] == "DELETE" for c in fake.calls)
    assert not is_open(store, code)


def test_an_administrator_template_is_refused_before_any_account(env, store, jf, alerts, fake):
    fake.users.append({"Id": "t1", "Name": "Tpl", "Policy": {"IsAdministrator": True, "EnableContentDeletion": True}})
    code = code_of(store)
    with pytest.raises(JellyfinError, match="administrator"):
        redeem(from_env(env | {"LOMBO_INVITE_TEMPLATE_USER": "Tpl"}), store, jf, alerts, code)
    assert fake.created() == []
    assert is_open(store, code)


def test_a_user_without_a_policy_is_an_error_for_the_policy(jf, monkeypatch):
    monkeypatch.setattr(jf, "_call", lambda *a, **k: {"Id": "x"})
    with pytest.raises(JellyfinError, match="no policy"):
        jf.update_policy("x", {"LoginAttemptsBeforeLockout": 3})


TEMPLATE_POLICY = {
    "IsAdministrator": False,
    "IsHidden": False,
    "IsDisabled": True,  # a disabled template is the usual set-up: the new account stays enabled
    "LoginAttemptsBeforeLockout": 9,
    "EnableAllFolders": False,
    "EnabledFolders": ["lib1"],
    "EnableContentDownloading": False,
    "EnableRemoteAccess": False,
}


def test_a_template_users_policy_is_copied_onto_the_new_account(env, store, jf, alerts, fake):
    fake.users.append({"Id": "t1", "Name": "Invite-Template", "Policy": dict(TEMPLATE_POLICY)})
    cfg = from_env(env | {"LOMBO_INVITE_TEMPLATE_USER": "invite-template"})
    out = redeem(cfg, store, jf, alerts, code_of(store))
    assert _user(fake, "Pat42")["Policy"] == {
        "IsAdministrator": False,
        "IsDisabled": False,
        "LoginAttemptsBeforeLockout": 3,
        "EnableAllFolders": False,
        "EnabledFolders": ["lib1"],
        "EnableContentDownloading": False,
        "EnableRemoteAccess": False,
    }
    assert fake.calls.count(("POST", f"/Users/{out.user_id}/Policy")) == 1  # one GET-modify-POST


def test_a_missing_template_user_fails_the_signup_and_keeps_the_link(env, store, jf, alerts, fake, hook):
    cfg = from_env(env | {"LOMBO_INVITE_TEMPLATE_USER": "gone"})
    code = code_of(store)
    with pytest.raises(JellyfinError, match="template user"):
        redeem(cfg, store, jf, alerts, code)
    assert not fake.created()
    assert is_open(store, code)
    assert "template user" in hook.messages[0]


def test_an_error_answer_after_the_account_was_made_carries_on(cfg, store, jf, alerts, fake, monkeypatch):
    # Jellyfin made the account and then answered 500 (a proxy in front timed out, a crash after the commit)
    real = jf.create_user

    def made_then_500(name, pin):
        real(name, pin)
        raise JellyfinError("POST /Users/New: HTTP 500", 500)

    monkeypatch.setattr(jf, "create_user", made_then_500)
    code = code_of(store)
    out = redeem(cfg, store, jf, alerts, code)
    assert fake.created() == ["Pat42"]
    assert store.user_ids(code) == [out.user_id]
    assert not is_open(store, code)


def test_a_three_use_link_makes_three_accounts(cfg, store, jf, alerts, fake):
    code = store.create("family", 7, time.time(), uses=3).code
    for name in ("Ana11", "Ben22", "Cy33"):
        redeem(cfg, store, jf, alerts, code, name=name)
    with pytest.raises(core.Refused, match="isn't valid"):
        redeem(cfg, store, jf, alerts, code, name="Dee44")
    assert fake.created() == ["Ana11", "Ben22", "Cy33"]
    assert store.listing(time.time())[0]["names"] == ["Ana11", "Ben22", "Cy33"]
