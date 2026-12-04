# Setup

## Contents

- [What you need](#what-you-need)
- [Steps](#steps)
- [The reverse proxy](#the-reverse-proxy)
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
   transcoding. That is what every friend will get.

## The reverse proxy

Send the whole site (or a path) to the app's port, keep `/api/admin/*` off the public site, and let the proxy
set `X-Forwarded-For`; then set `LOMBO_INVITE_TRUST_PROXY=true`. A Caddy example is in
[security.md](security.md#run-it-behind-a-reverse-proxy-with-https).

Under a path (`https://example.com/invite/`): forward `/invite/*` with the prefix stripped, and set
`LOMBO_INVITE_PUBLIC_URL=https://example.com/invite`. The page uses relative addresses, so it works there too.

## Your own pictures

Put PNG or JPEG files (square, 256 px or so, 512 KB at most each, 48 at most) in a folder, mount it read-only and
set `LOMBO_INVITE_AVATAR_DIR` to it (see `compose.example.yaml`). The file name is the picture's id and label:
`07-blue-sky.png` shows as "Blue sky", in file-name order. `doctor` and `check` list what was skipped and why.
Restart the app after changing the folder.

## Webhooks

The message is posted as JSON with the text under both `content` (Discord) and `text` (Slack and compatible).
You get one when a signup fails because of Jellyfin (at most one every 10 minutes), and when an account was made
but its lockout or picture could not be set. Wrong codes, taken names and weak PINs are the friend's to fix and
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
