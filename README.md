<p align="center"><img src="assets/banner.svg" alt="LomboInvite" width="100%"></p>

<p align="center">
  <a href="LICENSE"><img alt="License: GPL-3.0" src="https://img.shields.io/github/license/Lombo-Forge/lombo-invite"></a>
  <a href="https://github.com/Lombo-Forge/lombo-invite/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/Lombo-Forge/lombo-invite/ci.yml?branch=main&label=CI"></a>
  <a href="https://github.com/Lombo-Forge/lombo-invite/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://img.shields.io/github/actions/workflow/status/Lombo-Forge/lombo-invite/codeql.yml?branch=main&label=CodeQL"></a>
  <a href="https://github.com/Lombo-Forge/lombo-invite/releases"><img alt="Release" src="https://img.shields.io/github/v/release/Lombo-Forge/lombo-invite?include_prereleases"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-blue">
  <a href="https://ko-fi.com/datlombardo"><img alt="Support on Ko-fi" src="https://img.shields.io/badge/Ko--fi-support-FF5E5B?logo=ko-fi&logoColor=white"></a>
</p>

# LomboInvite

Invite links for Jellyfin: you make a link that works once (or for a group), your friend opens it, picks a name, a
PIN and a picture, and gets a Jellyfin account. The PIN is their Jellyfin password, so nobody makes a separate one.
New accounts can copy a template user's library access, and the page can carry your own name, colour and logo.

```text
$ lombo-invite create --days 7 --note "for Sam"
https://invite.example.com/join/q3Vb8x_Lk2PzR0aT
expires 2027-01-10 18:02 UTC (7 days); works once
```

The page walks through five short steps (welcome, name, PIN, picture, done) and works on a phone.

## Contents

- [Install in a minute](#install-in-a-minute)
- [Commands](#commands)
- [Settings](#settings)
- [What stays the same in 0.x](#what-stays-the-same-in-0x)
- [What is not verified](#what-is-not-verified)
- [FAQ](#faq)
- [Go further](#go-further)
- [Contributing and licence](#contributing-and-licence)

## Install in a minute

1. In Jellyfin, open Dashboard > API Keys and create a key for LomboInvite.
2. Copy `.env.example` to `.env` and fill in the Jellyfin URL and key, and `LOMBO_INVITE_PUBLIC_URL` (the
   `https://` address your reverse proxy gives this app).
3. Start it:
   ```sh
   mkdir data && sudo chown 999 data
   docker compose -f compose.example.yaml up -d
   docker compose -f compose.example.yaml exec lombo-invite lombo-invite doctor
   ```
4. Put it behind your reverse proxy with HTTPS ([docs/setup.md](docs/setup.md)), then make a link with
   `lombo-invite create` and open it in a private window to try it.

Read [docs/security.md](docs/security.md) before you open it to the internet.

## Commands

| Command | What it does |
|---|---|
| `lombo-invite serve` | Runs the join page and its API (what the container does). |
| `lombo-invite create [--days N] [--uses N] [--note TEXT]` | Makes a link that expires after N days (1 to 30, default 7) and works for `--uses` signups (1 to 1000, default 1). |
| `lombo-invite import FILE` | Adds your own codes, one per line: `code[,days[,uses[,note]]]`. Weak or duplicate codes are refused with the reason ([docs/setup.md](docs/setup.md#links-for-a-group-and-your-own-codes)). |
| `lombo-invite list` | The latest 100 invites: open, used, revoked or expired, `used/uses` and the names that joined. |
| `lombo-invite revoke ID` | Stops an open link from working. |
| `lombo-invite doctor` | Checks the settings, Jellyfin and its key, the database, the pictures and the address it listens on. Exit code 1 if anything fails. |
| `lombo-invite check` | Shows what the page would offer (link address, PIN rule, lockout, pictures, open invites). Changes nothing. |

With `LOMBO_INVITE_ADMIN_TOKEN` set, the same create, import, list and revoke are also an HTTP API for your own tools
([docs/architecture.md](docs/architecture.md#the-http-api)).

## Settings

Everything is an environment variable, listed with defaults in [.env.example](.env.example) and explained in
[docs/architecture.md](docs/architecture.md#settings). The ones people change most:

| Setting | Default | What it does |
|---|---|---|
| `LOMBO_INVITE_PUBLIC_URL` | required | The address friends open; links are built from it. |
| `LOMBO_INVITE_SITE_NAME` | `Jellyfin` | "You're invited to ...". |
| `LOMBO_INVITE_PIN_MIN_LENGTH` | `6` | Shortest PIN, 4 to 12. |
| `LOMBO_INVITE_PIN_DIGITS_ONLY` | `true` | `false` allows full passwords. |
| `LOMBO_INVITE_LOCKOUT_AFTER` | `3` | Wrong PINs before Jellyfin locks the new account (Jellyfin 12.4 sets none on its own). |
| `LOMBO_INVITE_TEMPLATE_USER` | empty | A Jellyfin user whose settings (libraries, downloads, limits) new accounts copy. Empty: Jellyfin's defaults, which open every library. |
| `LOMBO_INVITE_AVATAR_DIR` | built-in set | A folder of your own PNG or JPEG pictures. |
| `LOMBO_INVITE_ACCENT_COLOR`, `LOGO_FILE`, `WELCOME_TEXT`, `THEME_CSS` | today's look | Your colour, logo, a welcome line and your own stylesheet ([docs/setup.md](docs/setup.md#make-it-yours)). |
| `LOMBO_INVITE_TRUST_PROXY` | `false` | `true` behind a proxy that sets `X-Forwarded-For`, so the rate limits count each visitor. |
| `LOMBO_INVITE_WEBHOOK_URL` | empty | Alerts when a signup fails. |

## What stays the same in 0.x

Nothing yet: this is a first version and names may change before 1.0. Changes will be in the release notes.

## What is not verified

Be aware before you rely on it:

- **No independent security review.** It makes accounts on your server from the open internet. Read
  [docs/security.md](docs/security.md).
- **Tested against Jellyfin 12.4.0 only**, in a throwaway container: link, page (phone width and desktop), signup,
  password, picture, lockout, a spent link, a taken name, Jellyfin being down, a template user's policy, a 3-use
  link under 25 parallel signups, imported codes and a themed page. Other versions may differ.
- **"Made anyway"** (Jellyfin made the account but its answer never arrived, or was an error) is tested against a
  fake server only; it is hard to cause on purpose with a real one.
- **Never run behind a real reverse proxy** or on the internet. The Caddy example in the security notes is untested.
- Webhook delivery was tested only against a fake receiver, not Discord or Slack.

## FAQ

**Can someone make an account without a link?** No. Every call that can make an account needs an open code, and a
code is spent before the account is made.

**What if Jellyfin is down when my friend signs up?** The signup fails with "try again in a minute", the link keeps
working, and your webhook gets one message.

**What does the new account get?** Jellyfin's defaults for a new user, which include **every library**, downloads
and public sharing ([the list](docs/security.md#what-a-new-account-can-do)), or, with `LOMBO_INVITE_TEMPLATE_USER`
set, a copy of that user's settings. Plus the picture they picked and a login lockout. It is never an admin.

**Can one link sign up a whole family?** Yes: `create --uses 5`. It stops after five accounts, even if they all
press the button at once, and `list` shows who joined.

**Can I use codes I already have?** Yes, `lombo-invite import FILE` (or the admin API). Codes shorter than 12
characters, one character repeated, or already there are refused, with the reason.

**Can it look like my server?** Yes: a name, an accent colour, a logo, a welcome line and a stylesheet of your own
([docs/setup.md](docs/setup.md#make-it-yours)). They are served as files, so the page's strict security policy stays.

**Everyone gets "Too many tries".** Every visitor arrives from one address: your proxy or tunnel does not pass the
visitor's address, or `TRUST_PROXY` is off. See [docs/security.md](docs/security.md#guessing-codes).

**Can I use my own pictures?** Yes: mount a folder and set `LOMBO_INVITE_AVATAR_DIR`. The built-in twelve are plain
shapes made by `scripts/make-avatars.py`.

**Where do I manage links?** The CLI (`docker compose exec lombo-invite lombo-invite list`). There is no admin web
page; the optional API is for your own tools.

## Go further

The quick start above is the whole app; nothing here is needed to use it. When you want more:

- **Tune it:** every setting is in [Settings](#settings) and [.env.example](.env.example).
- **Build it into your own dashboard:** [docs/architecture.md](docs/architecture.md#the-http-api): the admin API, to make and list invites from your dashboard.
- **Change what it does:** open this repository in a coding agent and ask for the change; its `adapt` skill
  (`.claude/skills/adapt/`) keeps the safety checks in place. How the code is laid out: [docs/architecture.md](docs/architecture.md).
- **Wire it into a whole server**, next to the other Lombo-Forge apps, the way the author's is:
  [the map](https://github.com/Lombo-Forge/lombo/blob/main/docs/integrate.md).

## Contributing and licence

Contribution, security and conduct rules come from the [Lombo-Forge organisation](https://github.com/Lombo-Forge/.github). Licensed under [GPL-3.0](LICENSE). Credits are in [NOTICE.md](NOTICE.md). Not affiliated with or endorsed by the Jellyfin project.
