---
name: adapt
description: Change LomboInvite's name or PIN rules, settings, the join page and its theme, the pictures, invite uses and imports, the template user or the alerts without breaking its safety. Use when the user wants different behaviour, a new setting or a new Jellyfin call.
---

# Adapt LomboInvite

It makes accounts from the open internet: read `docs/security.md` before any change.

1. **Name or PIN rules:** `check_name()` / `check_pin()` in `core.py`, and the matching hint in `web/join.js` (the
   server has the last word). Write the test in `tests/test_core.py` first.
2. **A setting:** validate it in `config.py` (the error names the variable), add it to `SETTINGS`, `.env.example`
   and the table in `docs/architecture.md`; test a bad value in `tests/test_cli.py`.
3. **The signup order** (`signup.redeem`): one use of the code is taken (a single `UPDATE ... uses_left > 0`)
   before the account is made and given back on any failure before the account exists (never on a revoked invite).
   Do not move steps across that line; every path has a test in `tests/test_signup.py`. Any failure of
   `POST /Users/New` other than `400` runs the "made anyway" check before the use is given back.
4. **The database:** a schema change needs a migration in `store.py` (see `MIGRATE`) and a test that opens a
   database in the old shape (`tests/test_store.py`). Keep `claim` a single `UPDATE`.
5. **New-account policy:** `core.policy_changes()` and `core.KEEP_OWN`; never copy `IsAdministrator`, `IsHidden`,
   `IsDisabled` or the lockout from the template. A missing template user fails the signup before any account.
6. **A Jellyfin call:** a method in `jellyfin.py`, the route in the fake in `tests/conftest.py`, a test, and a try
   against a throwaway Jellyfin. Image uploads on 12.4 need a base64 body.
7. **The page:** `web/` only, no inline script or style (the CSP blocks them); text from settings goes in with
   `textContent`. An admin's look goes through `theme.py` as files (`/static/theme.css`, `/static/logo`), never
   inline. Check it in a real browser at phone width with no console CSP errors, and keep labels, focus and the
   keyboard working.
8. **Pictures:** edit `scripts/make-avatars.py` and run it, or point `AVATAR_DIR` at a folder.
9. **Run:** `pytest -q --cov`, `pre-commit run --all-files`. Both must pass.
