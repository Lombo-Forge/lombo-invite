# How it is built

## Contents

- [The shape](#the-shape)
- [Contracts](#contracts)
- [The signup, step by step](#the-signup-step-by-step)
- [The HTTP API](#the-http-api)
- [Settings](#settings)
- [What the commands print](#what-the-commands-print)
- [Safe by default](#safe-by-default)
- [Adding a setting or a Jellyfin call](#adding-a-setting-or-a-jellyfin-call)

## The shape

```
friend's browser --> server.py --> signup.py --> core.py (rules: name, PIN, invite status)
admin (token)    -->     |             |  \--> store.py  (SQLite: the invite codes)
                         |             |   \-> jellyfin.py (users, create, picture)
                         |             \-----> notify.py  (webhook when a signup fails)
                         \--> avatars.py (the picture set), theme.py (your look) and web/ (the join page)
cli.py: serve, create, import, list, revoke, doctor, check
```

## Contracts

| Module | Gets | Returns | Touches |
|---|---|---|---|
| `core.py` | plain values | `check_name()` and `check_pin()` raise `Refused(text)`; `status(row, now)` is `open`, `used`, `revoked` or `expired`; `clamp_days()`; `check_import(code, days, uses)` gives why an imported code is refused or `None`; `parse_import_line(line)`; `policy_changes(template_policy, lockout_after)` the fields to set on a new account; `made_anyway(name, before_ids, users)` gives the new user or `None` | nothing: no network, disk, clock or randomness |
| `store.py` | the database path, `now` from the caller | `create(note, days, now, uses)` and `add(code, ...)` a new `Invite(id, code, days, uses, expires_at)`; `import_codes(entries)` gives (added, refused); `listing()`; `revoke(id)`; `is_open(code)`; `uses(code)`; `claim(code)` takes one use and `release(code)` gives it back; `mark_used(code, name, user_id, now)`; `user_ids(code)` | one SQLite file (mode `0600` when it makes it); migrates a database from before `uses` in place |
| `jellyfin.py` | URL and API key | `users()`, `create_user(name, password)`, `update_policy(user_id, changes)` (GET-modify-POST), `delete_user(user_id)`, `set_picture(user_id, bytes, content_type)`, `public_info()`, `info()` | network; raises `JellyfinError(message, status)` (`status` is `None` for a timeout or a dropped connection) |
| `theme.py` | settings | `load(cfg)` gives `Theme(css, logo, logo_type)` or raises `ThemeError` | reads `LOGO_FILE` and `THEME_CSS` once |
| `avatars.py` | a folder | `Avatar(id, name, path, content_type)` list; `find(id)`; `data_uri()` | reads the folder |
| `signup.py` | store, Jellyfin, settings, code, name, PIN, avatar id | `Joined(name, user_id, picture_set)`, or raises `Refused` (show the text) or `JellyfinError` | store, Jellyfin, the webhook |
| `server.py` | settings, store, Jellyfin, avatars | a `ThreadingHTTPServer` (not started) | network |
| `notify.py` | url, text | nothing, or `NotifyError` | one webhook POST |
| `cli.py` | argv, environment | exit code | the only place that prints or reads the clock |

## The signup, step by step

1. The name and the PIN are checked first (`core.py`). A bad one is refused and the code stays usable.
2. One **use** of the code is taken (`claim`: one SQL `UPDATE ... SET uses_left = uses_left - 1` that only matches
   an unexpired, unrevoked code with `uses_left > 0`), so N people opening the same link at once get at most as
   many accounts as it has uses.
3. Jellyfin's user list is read; the name is checked again against every existing name, look-alikes
   (`Sarn` for `Sam`, `1ena` for `Lena`) and every admin's name. With `TEMPLATE_USER` set, that user is found in
   the same list (a missing one fails the signup here, before any account exists).
4. `POST /Users/New` with the name and the PIN as the password. A `400` means somebody took that name in the
   meantime ("That name is taken"). Any other failure, a timeout or a dropped connection may arrive **after**
   Jellyfin made the account, so the user list is read once more: a user with that name whose id was not there
   before is ours, and the signup carries on. Anything else gives the use back (`release`, never on a revoked
   invite) and the error goes up.
5. One GET-modify-POST of the account's policy: the template user's policy (fields in `core.KEEP_OWN` stay the
   account's own; an administrator template fails the signup at step 3) and the login lockout (`LOCKOUT_AFTER`;
   Jellyfin 12.4 makes API-created accounts with none). If it fails, the account is removed (`DELETE /Users/{id}`)
   and the use given back, so no account is left with Jellyfin's open defaults; an account found by "made anyway"
   is never removed (it may be somebody else's) and the webhook is told instead.
6. The join is recorded (name and user id, in the `joins` table). Then the picture is uploaded, except for an
   account found by "made anyway". A failure here does not fail the signup; it is logged and sent to the webhook.

## The HTTP API

All answers are JSON with `Cache-Control: no-store`. Errors are `{"ok": false, "message": "..."}`.

| Route | Who | What |
|---|---|---|
| `GET /join/{code}` | anyone | the join page (the same page for any code; it asks the API whether the code works) |
| `GET /static/{file}` | anyone | the page's CSS, script and icon |
| `GET /static/theme.css` | anyone | your look: the accent colour, the logo rule and `THEME_CSS`; empty by default |
| `GET /static/logo` | anyone | `LOGO_FILE` with its own content type; `404` without one |
| `GET /healthz` | anyone | `{"ok": true}` |
| `GET /api/join/{code}` | anyone, rate limited | `404` unless the code is open; else `{"site_name", "jellyfin_url", "welcome", "uses", "pin": {"min_length", "max_length", "digits_only"}, "avatars": [{"id", "name", "thumb"}]}` (`thumb` is a data URI; `welcome` is `WELCOME_TEXT` or null; `uses` is the link's total) |
| `POST /api/join` | anyone, rate limited | body `{"code", "name", "pin", "avatar"}`; `200 {"ok": true, "name", "picture_set"}`, `404` bad code, `422` name or PIN refused (`field` says which), `429` too many wrong codes or taken names, `502` Jellyfin trouble |
| `GET /api/admin/invites` | bearer `ADMIN_TOKEN` | `{"invites": [...]}` newest first, 100 at most |
| `POST /api/admin/invites` | bearer `ADMIN_TOKEN` | body `{"note", "days", "uses"}` (all optional; `uses` 1 to 1000, default 1); `201 {"id", "url", "days", "uses", "expires_at"}` |
| `POST /api/admin/invites/import` | bearer `ADMIN_TOKEN` | body `{"invites": [{"code", "days", "uses", "note"}, ...]}` (1 to 500, 64 KB at most; only `code` is required); `200 {"added": [{"index", "id", "url"}], "refused": [{"index", "reason"}]}`, indexes from 1; `400` when the shape is wrong |
| `POST /api/admin/invites/{id}/revoke` | bearer `ADMIN_TOKEN` | `200`, or `404` if it was not open |

An invite in a list is `{"id", "note", "status", "created_at", "expires_at", "uses", "used", "names", "used_at",
"url"}`: `used` is how many accounts it made, `names` their names, `used_at` the last join; `url` is only given while
the invite is open. Times are Unix seconds.

## Settings

Every setting is an environment variable with the `LOMBO_INVITE_` prefix, validated in `config.py`; a bad value
stops the app at start-up and names the variable.

| Setting | Default | What |
|---|---|---|
| `JELLYFIN_URL` | required | Where this app reaches Jellyfin. |
| `JELLYFIN_API_KEY` | required | An admin API key (Dashboard > API Keys). |
| `PUBLIC_URL` | required | Where friends open this app, used to build the links (`https://invite.example.com`). |
| `JELLYFIN_PUBLIC_URL` | empty | Where friends open Jellyfin; the last step links to it. |
| `SITE_NAME` | `Jellyfin` | The name the page uses ("You're invited to ..."). |
| `BIND` | `127.0.0.1:8097` | Address and port `serve` listens on. |
| `DB_FILE` | `/data/invites.db` | The SQLite file with the codes. |
| `ADMIN_TOKEN` | empty | Turns on the admin API. At least 24 visible characters. Empty: admin API off (the CLI still works). |
| `AVATAR_DIR` | empty | A folder of PNG or JPEG pictures to offer. Empty: the built-in set. |
| `PIN_MIN_LENGTH` | `6` | Shortest PIN, 4 to 12. |
| `PIN_DIGITS_ONLY` | `true` | `false` allows any characters (then it is a password, up to 64 characters). |
| `LOCKOUT_AFTER` | `3` | Wrong PINs before Jellyfin locks the new account, 1 to 20; `0` leaves Jellyfin's setting (none on 12.4). |
| `TRUST_PROXY` | `false` | `true`: the client address for the rate limit is the last one in `X-Forwarded-For`. Only behind a proxy that sets it. |
| `WEBHOOK_URL` | empty | Alerts when a signup fails. |
| `TEMPLATE_USER` | empty | A Jellyfin user (not an admin) whose policy each new account copies ([security.md](security.md#what-a-new-account-can-do)). Empty: Jellyfin's defaults. |
| `ACCENT_COLOR` | empty | `#rrggbb` for buttons and highlights. Empty: the built-in ember. |
| `LOGO_FILE` | empty | A PNG, JPEG or SVG (256 KB at most) shown above the card. |
| `WELCOME_TEXT` | empty | One line of plain text (300 characters at most) on the first step. |
| `THEME_CSS` | empty | A CSS file (64 KB at most) served at `/static/theme.css` after the page's own. |

A logo or theme file that is missing, too big or not what its name says stops `serve` at start-up (exit 1) and is a
`[FAIL]` in `doctor`.

## What the commands print

- `serve`: one line at start (`listening on ...`), then one line per request: address, method, route shape (the
  code is shown as `{code}`), status. Never a PIN, a name or a header; a successful signup logs the code's first
  three characters only.
- `create [--days N] [--uses N] [--note TEXT]`: the link on the first line, then `expires <date> (N days); works
  once` (or `works for N signups`). `--uses` outside 1 to 1000: exit 2.
- `import FILE`: one line per code added (`line L: added ID  <link>  (N days; works ...)`), one per line refused
  (`line L: refused, <why>`; the code itself is never printed), then `added A, refused R`. Exit 1 if any line was
  refused. The file is UTF-8 text, one invite per line: `code[,days[,uses[,note]]]` (days 7 and uses 1 when left
  out; the note is the rest of the line, commas and all); blank lines and lines starting with `#` are skipped.
- `list`: one line per invite, newest first: `id  status  used/uses  expires/last used  note  [names]  [link while open]`.
- `revoke ID`: `revoked ID`, or exit 1 with `[FAIL] invite ID is not open`.
- `doctor`: `[ ok ]`, `[warn]` or `[FAIL]` lines for the settings, Jellyfin (reachable, key accepted, user list
  readable), the template user (`[FAIL]` when missing or an admin, `[warn]` when not set), the database, the
  pictures, the look (logo and theme files), the webhook and the bind address. Exit 1 on any `[FAIL]`.
- `check`: what `serve` would offer, without starting it or changing anything: link address, PIN rule, lockout, the
  template user, the look, the pictures, open invites, whether the admin API is on. Exit 0.

## Safe by default

There is no dry run: a signup server that pretends to make accounts would only confuse the friend. Instead:

- `check` shows exactly what the page would offer and changes nothing; `doctor` tests every connection.
- Nothing can make an account without an open code, and a use is taken before the account is made.
- The admin API is off until `ADMIN_TOKEN` is set; `serve` listens on loopback by default.
- See [security.md](security.md) for the rate limits and what is refused.

## Adding a setting or a Jellyfin call

Setting: read it in `config.py` with a clear error, add it to `SETTINGS`, `.env.example` (a test keeps them in
step) and the table above. Jellyfin call: add a method in `jellyfin.py`, the route in the fake in
`tests/conftest.py`, a test, and try it against a throwaway Jellyfin before relying on it.
