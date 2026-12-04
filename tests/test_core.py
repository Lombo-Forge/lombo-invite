"""The pure rules: names, PINs, invite status, and 'made anyway'."""

import pytest

from lombo_invite import core


@pytest.mark.parametrize("name", ["Pat42", "abc", "a" * 24, "ZOE"])
def test_good_names(name):
    core.check_name(name)


@pytest.mark.parametrize("name", ["Pat Jones", "ab", "pat_j", "a" * 25, "", "Zoë1", "pat\n"])
def test_names_break_the_rule(name):
    with pytest.raises(core.Refused) as e:
        core.check_name(name)
    assert str(e.value) == core.NAME_RULE
    assert e.value.field == "name"


@pytest.mark.parametrize("name", ["Admin", "ROOT", "jellyfin", "Guest", "adrnin", "r00t"])
def test_reserved_words_and_their_lookalikes_are_taken(name):
    with pytest.raises(core.Refused, match=core.TAKEN):
        core.check_name(name)


@pytest.mark.parametrize("name", ["sam", "SAM", "Sarn", "5am", "Lena", "1ena", "LENA", "B0ss"])
def test_existing_names_and_lookalikes_are_taken(name):
    with pytest.raises(core.Refused, match=core.TAKEN):
        core.check_name(name, admin_names=["Boss"], existing=["Sam", "lena"])


def test_an_unrelated_name_passes_the_existing_check():
    core.check_name("Pat42", admin_names=["Boss"], existing=["Sam", "Lena"])


def test_fold_is_case_and_lookalike_folding():
    assert core.fold("Michae1") == core.fold("michael")
    assert core.fold("vvill") == core.fold("Will")


@pytest.mark.parametrize("pin", ["482915", "121212", "123123", "100000", "135791", "9876541"])
def test_good_pins(pin):
    core.check_pin(pin, 6, True)


@pytest.mark.parametrize("pin", ["123456", "654321", "111111", "000000", "345678", "012345", "9876543"])
def test_weak_pins_get_the_message(pin):
    with pytest.raises(core.Refused) as e:
        core.check_pin(pin, 6, True)
    assert str(e.value) == core.WEAK
    assert e.value.field == "pin"


@pytest.mark.parametrize("pin", ["48291", "4829", "", "48 915", "abcdef", "48291x", "٤٨٢٩١٥", "1" * 13])
def test_bad_shape(pin):
    with pytest.raises(core.Refused) as e:
        core.check_pin(pin, 6, True)
    assert str(e.value) != core.WEAK


def test_min_length_is_a_setting():
    core.check_pin("4829", 4, True)
    with pytest.raises(core.Refused, match="at least 8"):
        core.check_pin("4829153", 8, True)


def test_passwords_when_digits_only_is_off():
    core.check_pin("correct horse", 6, False)
    core.check_pin("x" * 7 + "y", 6, False)
    for bad in ("aaaaaaaa", "abc", "x" * 65, "tab\there", "123456"):
        with pytest.raises(core.Refused):
            core.check_pin(bad, 6, False)


def test_days_are_clamped():
    assert (core.clamp_days(0), core.clamp_days(7), core.clamp_days(999)) == (1, 7, core.MAX_DAYS)


def test_status_order():
    row = {"used_at": None, "revoked": 0, "expires_at": 100.0}
    assert core.status(row, 50) == "open"
    assert core.status(row, 100) == "expired"
    assert core.status(row | {"revoked": 1}, 200) == "revoked"
    assert core.status(row | {"revoked": 1, "used_at": 10.0}, 200) == "used"


def test_made_anyway_only_finds_a_new_user_of_that_name():
    users = [{"Id": "x1", "Name": "Sam"}, {"Id": "n9", "Name": "pat42"}]
    assert core.made_anyway("Pat42", {"x1"}, users) == {"Id": "n9", "Name": "pat42"}
    assert core.made_anyway("Pat42", {"x1", "n9"}, users) is None  # it was there before the POST
    assert core.made_anyway("Lee7", {"x1"}, users) is None
