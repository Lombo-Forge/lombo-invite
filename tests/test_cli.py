"""The commands, the settings and the picture folder."""

import re
from pathlib import Path

import pytest

from lombo_invite import avatars
from lombo_invite.cli import main
from lombo_invite.config import PREFIX, SETTINGS, ConfigError, from_env

ROOT = Path(__file__).resolve().parent.parent


def test_create_list_revoke(env, capsys):
    assert main(["create", "--days", "3", "--note", "for Pat"], env) == 0
    out = capsys.readouterr().out.splitlines()
    assert re.fullmatch(r"https://invite\.example\.com/join/[A-Za-z0-9_-]{16}", out[0])
    assert "3 days" in out[1]
    assert main(["list"], env) == 0
    line = capsys.readouterr().out.strip()
    assert "open" in line
    assert "for Pat" in line
    assert out[0] in line
    assert main(["revoke", "1"], env) == 0
    assert capsys.readouterr().out.strip() == "revoked 1"
    assert main(["revoke", "1"], env) == 1
    assert "not open" in capsys.readouterr().err
    main(["list"], env)
    assert "revoked" in capsys.readouterr().out
    assert out[0] not in capsys.readouterr().out


def test_list_when_empty(env, capsys):
    assert main(["list"], env) == 0
    assert "No invites yet" in capsys.readouterr().out


def test_doctor_all_good(env, capsys):
    assert main(["doctor"], env) == 0
    out = capsys.readouterr().out
    assert "[ ok ] Jellyfin reachable: Fake 12.4.0" in out
    assert "[ ok ] pictures: 12" in out
    assert "[FAIL]" not in out
    assert "[warn] PUBLIC_URL" not in out


def test_doctor_bad_key_and_warnings(env, capsys, tmp_path):
    (tmp_path / "pics").mkdir()
    bad = env | {
        "LOMBO_INVITE_JELLYFIN_API_KEY": "wrong",
        "LOMBO_INVITE_PUBLIC_URL": "http://invite.example.com",
        "LOMBO_INVITE_BIND": "0.0.0.0:8097",
        "LOMBO_INVITE_AVATAR_DIR": str(tmp_path / "pics"),
    }
    assert main(["doctor"], bad) == 1
    out = capsys.readouterr().out
    assert "[FAIL] Jellyfin: GET /System/Info: HTTP 401" in out
    assert "[FAIL] pictures: 0" in out
    assert "[warn] PUBLIC_URL is not https" in out
    assert "[warn] BIND 0.0.0.0:8097" in out


def test_doctor_unreachable_and_bad_database(env, capsys, tmp_path):
    (tmp_path / "file").write_text("x")
    bad = env | {
        "LOMBO_INVITE_JELLYFIN_URL": "http://127.0.0.1:9",
        "LOMBO_INVITE_DB_FILE": str(tmp_path / "file" / "x.db"),
    }
    assert main(["doctor"], bad) == 1
    out = capsys.readouterr().out
    assert "[FAIL] Jellyfin: GET /System/Info/Public" in out
    assert "[FAIL] database" in out


def test_check_shows_what_the_page_offers_and_changes_nothing(env, capsys, fake):
    assert main(["check"], env) == 0
    out = capsys.readouterr().out
    assert "https://invite.example.com/join/<code>" in out
    assert "6 to 12 characters, digits only" in out
    assert "pictures:         12" in out
    assert "open invites:     0" in out
    assert "admin API:        off" in out
    assert fake.calls == []  # never talks to Jellyfin


def test_check_with_a_bad_database(env, capsys, tmp_path):
    (tmp_path / "file").write_text("x")
    assert main(["check"], env | {"LOMBO_INVITE_DB_FILE": str(tmp_path / "file" / "x.db")}) == 0
    assert "open invites:     unknown" in capsys.readouterr().out


def test_a_command_with_an_unusable_database_fails_cleanly(env, capsys, tmp_path):
    (tmp_path / "file").write_text("x")
    assert main(["list"], env | {"LOMBO_INVITE_DB_FILE": str(tmp_path / "file" / "x.db")}) == 1
    assert "[FAIL]" in capsys.readouterr().err


def test_bad_settings_exit_2(env, capsys):
    assert main(["check"], env | {"LOMBO_INVITE_PIN_MIN_LENGTH": "3"}) == 2
    assert "PIN_MIN_LENGTH" in capsys.readouterr().err


def test_serve_starts_and_stops(env, monkeypatch, capsys):
    from lombo_invite import server

    class Fake:
        def __init__(self, *a, **k):
            pass

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            pass

    monkeypatch.setattr(server, "make_server", Fake)
    assert main(["serve"], env) == 0
    assert "listening on 127.0.0.1:8097" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LOMBO_INVITE_JELLYFIN_URL", "jellyfin:8096"),
        ("LOMBO_INVITE_JELLYFIN_API_KEY", "changeme"),
        ("LOMBO_INVITE_PUBLIC_URL", ""),
        ("LOMBO_INVITE_PUBLIC_URL", "https://x.example.com/?a=1"),
        ("LOMBO_INVITE_JELLYFIN_PUBLIC_URL", "jf.example.com"),
        ("LOMBO_INVITE_SITE_NAME", "x" * 41),
        ("LOMBO_INVITE_BIND", "localhost:8097"),
        ("LOMBO_INVITE_BIND", "127.0.0.1:99999"),
        ("LOMBO_INVITE_ADMIN_TOKEN", "short"),
        ("LOMBO_INVITE_ADMIN_TOKEN", "a b" * 20),
        ("LOMBO_INVITE_PIN_MIN_LENGTH", "13"),
        ("LOMBO_INVITE_PIN_MIN_LENGTH", "six"),
        ("LOMBO_INVITE_PIN_DIGITS_ONLY", "treu"),
        ("LOMBO_INVITE_TRUST_PROXY", "maybe"),
        ("LOMBO_INVITE_LOCKOUT_AFTER", "21"),
        ("LOMBO_INVITE_LOCKOUT_AFTER", "three"),
        ("LOMBO_INVITE_WEBHOOK_URL", "ftp://x"),
        ("LOMBO_INVITE_TEMPLATE_USER", "x" * 65),
        ("LOMBO_INVITE_ACCENT_COLOR", "red"),
        ("LOMBO_INVITE_ACCENT_COLOR", "#12345"),
        ("LOMBO_INVITE_ACCENT_COLOR", "#123456;}body{x:y"),
        ("LOMBO_INVITE_LOGO_FILE", "/x/logo.gif"),
        ("LOMBO_INVITE_LOGO_FILE", "/x/logo"),
        ("LOMBO_INVITE_WELCOME_TEXT", "x" * 301),
        ("LOMBO_INVITE_WELCOME_TEXT", "two\nlines"),
    ],
)
def test_config_rejects_bad_values_and_names_the_setting(env, name, value):
    with pytest.raises(ConfigError, match=name.removeprefix(PREFIX)):
        from_env({**env, name: value})


def test_config_defaults(env):
    cfg = from_env(env)
    assert cfg.bind == ("127.0.0.1", 8097)
    assert cfg.pin_min_length == 6
    assert cfg.pin_digits_only is True
    assert cfg.admin_token is None
    assert cfg.trust_proxy is False
    assert cfg.site_name == "Jellyfin"
    assert from_env(env | {"LOMBO_INVITE_BIND": "[::1]:8097"}).bind == ("::1", 8097)


def test_every_setting_is_in_env_example_and_used():
    listed = set(re.findall(rf"^{PREFIX}(\w+)=", (ROOT / ".env.example").read_text(), re.M))
    assert listed == set(SETTINGS)
    code = (ROOT / "src" / "lombo_invite" / "config.py").read_text()
    assert {s for s in SETTINGS if f'get("{s}"' in code} == set(SETTINGS)


def test_built_in_pictures():
    found, skipped = avatars.scan(None)
    assert len(found) == 12
    assert skipped == []
    assert found[0].id == "01-ember-disc"
    assert found[0].name == "Ember disc"
    assert all(a.path.read_bytes().startswith(b"\x89PNG") for a in found)


def test_own_picture_folder_skips_what_it_cannot_use(tmp_path):
    (tmp_path / "02-b.jpg").write_bytes(b"\xff\xd8jpeg")
    (tmp_path / "01-a.png").write_bytes(b"\x89PNG")
    (tmp_path / "01-a.PNG.png").write_bytes(b"\x89PNG")  # a dot in the name
    (tmp_path / "big.png").write_bytes(b"x" * (avatars.MAX_BYTES + 1))
    (tmp_path / "dir.png").mkdir()
    (tmp_path / "notes.txt").write_text("ignored")
    found, skipped = avatars.scan(str(tmp_path))
    assert [(a.id, a.content_type) for a in found] == [("01-a", "image/png"), ("02-b", "image/jpeg")]
    assert len(skipped) == 3
    assert avatars.data_uri(found[1]).startswith("data:image/jpeg;base64,")
    assert avatars.find(found, "02-b") is found[1]
    assert avatars.find(found, None) is None


def test_picture_folder_limits(tmp_path):
    for i in range(avatars.MAX_COUNT + 1):
        (tmp_path / f"{i:03d}.png").write_bytes(b"\x89PNG")
    (tmp_path / "A.png").write_bytes(b"\x89PNG")
    (tmp_path / "A.jpg").write_bytes(b"\xff\xd8")
    found, skipped = avatars.scan(str(tmp_path))
    assert len(found) == avatars.MAX_COUNT
    assert any("more than" in s for s in skipped)
    assert avatars.scan(str(tmp_path / "missing")) == ([], [f"{tmp_path / 'missing'}: No such file or directory"])
    assert avatars.label("07_blue-sky") == "Blue sky"
    assert avatars.label("123") == "123"


def test_check_shows_the_lockout(env, capsys):
    main(["check"], env | {"LOMBO_INVITE_LOCKOUT_AFTER": "0"})
    assert "none on 12.4" in capsys.readouterr().out
    main(["check"], env)
    assert "after 3 wrong PINs" in capsys.readouterr().out


def test_create_with_uses_and_list_shows_who_joined(env, capsys):
    assert main(["create", "--uses", "3", "--note", "family"], env) == 0
    out = capsys.readouterr().out.splitlines()
    assert "works for 3 signups" in out[1]
    code = out[0].rsplit("/", 1)[1]
    from lombo_invite.store import Store

    store = Store(env["LOMBO_INVITE_DB_FILE"])
    store.claim(code, 1.0)
    store.mark_used(code, "Ana11", "n1", 2.0)
    main(["list"], env)
    line = capsys.readouterr().out.strip()
    assert "open     1/3" in line
    assert "Ana11" in line
    assert out[0] in line
    for bad in ("0", "1001"):
        assert main(["create", "--uses", bad], env) == 2
        assert "--uses must be 1 to 1000" in capsys.readouterr().err


def test_import_a_file(env, capsys, tmp_path):
    f = tmp_path / "codes.txt"
    f.write_text(
        "# our own codes\n"
        "Family-Link-2026,14,5,cousins, aunts\n"
        "\n"
        "short\n"
        "Family-Link-2026\n"
        "Another_code_99,x\n"
        "Third-code-0003\n"
    )
    assert main(["import", str(f)], env) == 1  # something was refused
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("line 2: added 1  https://invite.example.com/join/Family-Link-2026  (14 days; works for 5")
    assert out[1].startswith("line 7: added 2")
    assert out[2:5] == [
        "line 4: refused, the code must be 8 to 64 letters, digits, - or _",
        "line 5: refused, that code is already there",
        "line 6: refused, days and uses must be whole numbers",
    ]
    assert out[5] == "added 2, refused 3"
    assert "short" not in "\n".join(out)  # refused codes are never printed back
    f.write_text("Fourth-code-0004\n")
    assert main(["import", str(f)], env) == 0
    assert main(["import", str(tmp_path / "missing.txt")], env) == 1
    assert "[FAIL]" in capsys.readouterr().err


def test_doctor_checks_the_template_user(env, capsys, fake):
    fake.users.append({"Id": "t1", "Name": "Template", "Policy": {"IsAdministrator": False}})
    assert main(["doctor"], env | {"LOMBO_INVITE_TEMPLATE_USER": "template"}) == 0
    assert "[ ok ] template user 'template'" in capsys.readouterr().out
    assert main(["doctor"], env | {"LOMBO_INVITE_TEMPLATE_USER": "Boss"}) == 1
    assert "is an administrator" in capsys.readouterr().out
    assert main(["doctor"], env | {"LOMBO_INVITE_TEMPLATE_USER": "nobody"}) == 1
    assert "template user 'nobody' not found" in capsys.readouterr().out
    assert main(["doctor"], env) == 0
    assert "[warn] TEMPLATE_USER is empty" in capsys.readouterr().out


def test_doctor_and_check_show_the_look(env, capsys, tmp_path):
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    look = env | {
        "LOMBO_INVITE_LOGO_FILE": str(tmp_path / "logo.png"),
        "LOMBO_INVITE_ACCENT_COLOR": "#2a9d8f",
        "LOMBO_INVITE_WELCOME_TEXT": "Hello",
    }
    assert main(["doctor"], look) == 0
    assert "a logo" in capsys.readouterr().out
    main(["check"], look)
    out = capsys.readouterr().out
    assert "accent colour:    #2a9d8f" in out
    assert "welcome text:     Hello" in out
    assert main(["doctor"], look | {"LOMBO_INVITE_THEME_CSS": str(tmp_path / "none.css")}) == 1
    assert "[FAIL] look: THEME_CSS" in capsys.readouterr().out
