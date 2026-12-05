# AGENTS.md

Notes for an AI coding agent (or a person) working in this repo. `CLAUDE.md` pulls this file in.

## Contents

- [What this is](#what-this-is)
- [Layout](#layout)
- [Rules](#rules)
- [Test](#test)
- [Working efficiently](#working-efficiently)
- [Skills](#skills-claudeskills)

## What this is

LomboInvite is a small Python 3.12 web app that makes Jellyfin accounts from invite links: an admin makes a code
that works once (or for N signups) and expires; the friend opens the join page, picks a name, a PIN (their Jellyfin password) and a
picture. It faces the internet, so **every change is a security change**: read [docs/security.md](docs/security.md)
first. Standard library only (add a dependency only when it clearly earns its place).

## Layout

| Path | What |
|---|---|
| `src/lombo_invite/core.py` | The rules. Pure: no network, disk, clock or randomness. Name and PIN rules, invite status, import rules, the template policy, `made_anyway()`. |
| `src/lombo_invite/store.py` | The invite codes in SQLite. `claim()` takes one use in one UPDATE; migrates an old database. |
| `src/lombo_invite/jellyfin.py` | Jellyfin calls: users, create, policy (GET-modify-POST), picture (base64 body). |
| `src/lombo_invite/signup.py` | The signup order: check, take a use, create, give it back on failure, policy (template + lockout; removes the account if that fails), picture. |
| `src/lombo_invite/server.py` | The HTTP server: page, public API, rate limits, admin API. |
| `src/lombo_invite/avatars.py` | The picture folder (built-in set in `avatars/`). |
| `src/lombo_invite/theme.py` | The admin's look (accent, logo, theme CSS), served as files so the CSP stays strict. |
| `src/lombo_invite/web/` | The join page: `join.html`, `join.css`, `join.js`, `icon.svg`. No inline script or style (the CSP forbids it). |
| `src/lombo_invite/cli.py` | `serve`, `create`, `list`, `revoke`, `doctor`, `check`. |
| `src/lombo_invite/config.py`, `notify.py` | Settings from `LOMBO_INVITE_*`; webhook alerts. |
| `scripts/make-avatars.py` | Draws the 12 built-in pictures. |
| `tests/` | pytest, with a fake Jellyfin (12.4's quirks included) and webhook in `conftest.py`. |
| `docs/` | One topic per file, each with a `## Contents` list. `architecture.md` holds the contracts and the API. |

## Rules

- **A code is spent before any account is made, and given back if the account was not made.** Keep the order in
  `signup.redeem()`; a test covers each failure path. A timeout on `POST /Users/New` may come after Jellyfin made
  the account: look once more (`core.made_anyway`) before giving the code back.
- **Nothing that can make an account is reachable without an open code.** New public routes need a reason, the
  rate limit and a test.
- **Never log or alert a PIN, a full code, a header or the admin token.**
- **Keep `core.py` pure.** There is no dry run (it would only confuse a friend); `check` changes nothing and `doctor` tests every connection.
- **A new setting** goes in `config.py` (validated, message names the variable), `SETTINGS`, `.env.example` (a test
  keeps them in step) and the table in `docs/architecture.md`.
- **Never put private details in the repo:** real hostnames, IPs, webhook URLs, keys, local paths. Use
  `jellyfin.example.com`, `changeme`. `scripts/leak-check.sh` enforces it; patterns live in `scripts/leak-patterns.txt`.
- Plain language in docs and on the page. Never imply the Jellyfin project made this.
- The Lombo look (every icon has the Lombo L) is in `docs/branding.md`.

## Test

```sh
pip install -e '.[dev]'
pre-commit install            # once: runs the checks below before every commit
pre-commit run --all-files    # ruff lint + format, strict mypy, file hygiene, leak check
pytest -q --cov               # tests with coverage (the gate is `fail_under` in pyproject.toml)
```

These are the same checks CI runs. Do not loosen a rule to make a change pass; fix the code, or say why in a
comment next to a narrow `noqa`. A change to the page needs a look in a real browser at phone width too.

Without Python installed: `docker run --rm -v "$PWD:/w" -w /w python:3.12-slim sh -c "pip install -q -e '.[dev]' && pytest -q"`.
Tests use a fake server; before claiming a Jellyfin behaviour works, check it against a throwaway Jellyfin
container, never someone's real server.

## Working efficiently

- Optional tools that live in your own profile, not in this repo. Skip any you do not have.
- Graphify: build the code-only graph with `graphify update .` (never `/graphify .`, which costs tokens) and run
  `graphify query "<question>"` before grepping. `graphify-out/` is generated and gitignored; INFERRED edges are guesses.
- Ponytail: the smallest change that fully solves the task. Keep diffs small and focused.

## Skills (`.claude/skills/`)

- `install-into-my-stack`: put it next to Jellyfin and a reverse proxy, run `doctor`, make a test link.
- `troubleshoot`: read `doctor` output, logs and what the friend sees.
- `adapt`: change the name or PIN rules, settings, the page or the pictures safely.
- `ship-a-change`, `release`: get a change into `main`; cut a release.
