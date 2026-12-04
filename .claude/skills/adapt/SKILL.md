---
name: adapt
description: Change LomboInvite's name or PIN rules, settings, the join page, the pictures or the alerts without breaking its safety. Use when the user wants different behaviour, a new setting or a new Jellyfin call.
---

# Adapt LomboInvite

It makes accounts from the open internet: read `docs/security.md` before any change.

1. **Name or PIN rules:** `check_name()` / `check_pin()` in `core.py`, and the matching hint in `web/join.js` (the
   server has the last word). Write the test in `tests/test_core.py` first.
2. **A setting:** validate it in `config.py` (the error names the variable), add it to `SETTINGS`, `.env.example`
   and the table in `docs/architecture.md`; test a bad value in `tests/test_cli.py`.
3. **The signup order** (`signup.redeem`): the code is spent before the account is made and given back on any
   failure before the account exists. Do not move steps across that line; every path has a test in `tests/test_signup.py`.
4. **A Jellyfin call:** a method in `jellyfin.py`, the route in the fake in `tests/conftest.py`, a test, and a try
   against a throwaway Jellyfin. Image uploads on 12.4 need a base64 body.
5. **The page:** `web/` only, no inline script or style (the CSP blocks them). Check it in a real browser at phone
   width, and keep labels, focus and the keyboard working.
6. **Pictures:** edit `scripts/make-avatars.py` and run it, or point `AVATAR_DIR` at a folder.
7. **Run:** `pytest -q --cov`, `pre-commit run --all-files`. Both must pass.
