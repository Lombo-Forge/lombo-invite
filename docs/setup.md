# Setup

## Contents

- [What you need](#what-you-need)
- [Steps](#steps)
- [The reverse proxy](#the-reverse-proxy)
- [What new accounts get: a template user](#what-new-accounts-get-a-template-user)
- [Links for a group, and your own codes](#links-for-a-group-and-your-own-codes)
- [Make it yours](#make-it-yours)
- [Your own pictures](#your-own-pictures)
- [Webhooks](#webhooks)
- [Running without Docker](#running-without-docker)
- [Backups](#backups)

## What you need

- Jellyfin (tested with 12.4.0) and an API key just for this app (Dashboard > API Keys). The key can make
  accounts: keep it secret.
- A reverse proxy that does HTTPS (Caddy, nginx, Traefik) and an address for the join page, such as
  `invite.example.com` or a path on a site you already have.
- Optional: a webhook URL (Discord, Slack, or a bridge such as Apprise for ntfy, Gotify or email).

## Steps

1. Copy `.env.example` to `.env`. Fill in `LOMBO_INVITE_JELLYFIN_URL`, `LOMBO_INVITE_JELLYFIN_API_KEY` and
   `LOMBO_INVITE_PUBLIC_URL`. Set `LOMBO_INVITE_JELLYFIN_PUBLIC_URL` to where friends open Jellyfin, so the last
   step links there, and `LOMBO_INVITE_SITE_NAME` to what you call your server.
2. Make the data folder writable by the container user: `mkdir data && sudo chown 999 data`.
3. `docker compose -f compose.example.yaml up -d`.
4. `docker compose -f compose.example.yaml exec lombo-invite lombo-invite doctor` and fix every `[FAIL]`. The
   `[warn]` about `BIND` is expected in a container; the one about `https` is not once the proxy is in place.
5. `... exec lombo-invite lombo-invite check` shows what the page will offer.
6. Set up the reverse proxy (below), then `... exec lombo-invite lombo-invite create --note "test"` and open the
   link in a private window. Make a test account, sign in to Jellyfin with it, then delete it in the dashboard.
7. In Jellyfin, check what a new user gets (Dashboard > Users > the test account): libraries, downloads,
   transcoding. That is what every friend will get. Without a template user that is **every library**: set one up
   ([below](#what-new-accounts-get-a-template-user)) unless that is what you want.

## The reverse proxy

Send the whole site (or a path) to the app's port, keep `/api/admin/*` off the public site, and let the proxy
set `X-Forwarded-For`; then set `LOMBO_INVITE_TRUST_PROXY=true`. A Caddy example is in
[security.md](security.md#run-it-behind-a-reverse-proxy-with-https).

Under a path (`https://example.com/invite/`): forward `/invite/*` with the prefix stripped, and set
`LOMBO_INVITE_PUBLIC_URL=https://example.com/invite`. The page uses relative addresses, so it works there too.

## What new accounts get: a template user

Jellyfin gives an account made through its API every library, downloads, remote access, public sharing and live TV
(the full list is in [security.md](security.md#what-a-new-account-can-do)). To choose instead:

1. Dashboard > Users > +: make an ordinary user, for example `invite-template`, with any password.
2. On its pages, set what friends should get: the libraries under Access, downloads, live TV, a session or bitrate
   limit. Then tick "Disable this user" so nobody signs in with it (new accounts stay enabled).
3. Set `LOMBO_INVITE_TEMPLATE_USER=invite-template`, restart, run `doctor` (it fails if the user is missing or an
   admin), and make a test account to check.

Each new account then copies that policy, apart from admin rights (never), hidden, disabled, the lockout (this app's
`LOCKOUT_AFTER`) and the sign-in providers. Change the template any time; it applies to accounts made after that.

## Links for a group, and your own codes

A link can be used by more than one person: `lombo-invite create --uses 5 --note "book club"` works for five
signups, then stops. `lombo-invite list` shows `2/5` and the names that joined. A failed signup gives its use back.
Anybody with the link can use the rest, so revoke it once the group is in.

To use codes you made yourself (printed on cards, or moved from another tool), put them in a text file, one per line:

```text
# code[,days[,uses[,note]]]   days 7 and uses 1 when left out; the note may hold commas
Family-Link-2026,14,5,cousins, aunts
Q7mX2vR9pL4kT8sN
Book-club-winter-26,30,8
```

```sh
docker compose -f compose.example.yaml exec -T lombo-invite lombo-invite import /dev/stdin < codes.txt
```

Each line is added or refused with its reason (too short, not 12 to 64 letters, digits, `-` or `_`, one character
repeated, already there, days not 1 to 30, uses not 1 to 1000). The output gives each new link. Make codes with a
password generator; a guessable code is a guessable link. The admin API takes the same list as JSON
(`POST /api/admin/invites/import`, [architecture.md](architecture.md#the-http-api)).

## Make it yours

Today's look is the default: nothing to set. Five settings change it, each optional:

| Setting | Example | What it does |
|---|---|---|
| `LOMBO_INVITE_SITE_NAME` | `Home Cinema` | "You're invited to Home Cinema", and the tab title. |
| `LOMBO_INVITE_ACCENT_COLOR` | `#2a9d8f` | Buttons, progress dots and the picked picture. `#` and six hex digits. |
| `LOMBO_INVITE_LOGO_FILE` | `/look/logo.svg` | A PNG, JPEG or SVG above the card, up to 72 px tall. 256 KB at most. |
| `LOMBO_INVITE_WELCOME_TEXT` | `Movie night is every Friday. Pick a name and pull up a chair.` | One line of plain text on the first step (no HTML). |
| `LOMBO_INVITE_THEME_CSS` | `/look/theme.css` | Your own stylesheet, loaded after the page's, so it can change anything. |

Put the files in a folder, mount it read-only (`- ./look:/look:ro` in `compose.example.yaml`) and restart; `doctor`
says whether they load. A stylesheet that changes the colours the page is built on:

```css
/* look/theme.css */
:root { --bg: #0b1416; --surface: #12211f; --surface-2: #1d3330; --line: #2c4a46;
        --text: #e9f5f3; --muted: #9fbab5; --ember-2: #7fd1c4; }
.card { border-radius: 18px; }
```

The variables are at the top of `src/lombo_invite/web/join.css`: `--ember` and `--ember-2` are the accent (the
button's gradient runs from `--ember-2` to `--ember`; `ACCENT_COLOR` sets both). The page's strict security policy
still applies: your CSS can use this app's own files and `data:` images, but no outside fonts or images.

| Default | With the settings above |
|---|---|
| ![The first step with the default look](screenshot-default.png) | ![The first step with a logo, a teal accent, a welcome line and a 5-use link](screenshot-themed.png) |

## Your own pictures

Put PNG or JPEG files (square, 256 px or so, 512 KB at most each, 48 at most) in a folder, mount it read-only and
set `LOMBO_INVITE_AVATAR_DIR` to it (see `compose.example.yaml`). The file name is the picture's id and label:
`07-blue-sky.png` shows as "Blue sky", in file-name order. `doctor` and `check` list what was skipped and why.
Restart the app after changing the folder.

## Webhooks

The message is posted as JSON with the text under both `content` (Discord) and `text` (Slack and compatible).
You get one when a signup fails because of Jellyfin or a missing template user (at most one every 10 minutes), and
when an account was made but its lockout, template policy or picture could not be set. Wrong codes, taken names and weak PINs are the friend's to fix and
send nothing.

## Running without Docker

```sh
pip install .
export LOMBO_INVITE_JELLYFIN_URL=http://127.0.0.1:8096 LOMBO_INVITE_JELLYFIN_API_KEY=... \
       LOMBO_INVITE_PUBLIC_URL=https://invite.example.com LOMBO_INVITE_DB_FILE=$HOME/.local/share/lombo-invite/invites.db
lombo-invite doctor && lombo-invite serve
```

It listens on `127.0.0.1:8097` by default.

## Backups

The only state is the SQLite file (`/data/invites.db`). Losing it only loses the list of links; the accounts are in
Jellyfin.
