# Security notes

## Contents

- [What it is, and what it can do](#what-it-is-and-what-it-can-do)
- [Invite codes](#invite-codes)
- [Reusable links and your own codes](#reusable-links-and-your-own-codes)
- [Guessing codes](#guessing-codes)
- [PIN strength and Jellyfin's lockout](#pin-strength-and-jellyfins-lockout)
- [What a new account can do](#what-a-new-account-can-do)
- [Run it behind a reverse proxy with HTTPS](#run-it-behind-a-reverse-proxy-with-https)
- [The admin API](#the-admin-api)
- [What it refuses](#what-it-refuses)
- [Your own look](#your-own-look)
- [What it never logs](#what-it-never-logs)
- [What it trusts](#what-it-trusts)
- [Limits of this design](#limits-of-this-design)

This is the author's own threat model. **There has been no independent security review.** It was tested against
a throwaway Jellyfin 12.4 and a real browser, never on a server open to the internet.

## What it is, and what it can do

A small web server that makes Jellyfin accounts. It holds an **admin API key** for Jellyfin, so treat the
container like any other admin tool. What a visitor can do with it is narrow on purpose:

- **Without an open code:** load the empty page and its script and style. Nothing else. A lookup or a signup with
  a wrong, used, revoked or expired code gets the same `404`.
- **With an open code:** see the PIN rule, the site name and the pictures, and make **one** ordinary
  (non-admin) Jellyfin account with a name and password of their choice (more with a reusable link, up to its
  uses). The new account gets Jellyfin's own defaults for new users, or your template user's settings
  ([below](#what-a-new-account-can-do)).
- It never changes or deletes an existing account and never reads anyone's media.

## Invite codes

- 16 characters from Python's `secrets` module (96 random bits). Stored in plain text in the SQLite file, so
  protect that file like a password list of unused links. The app makes the file with mode `0600` (and its folder
  `0700` if it makes that too); a file that is already there keeps its mode.
- A code works **once** unless you gave it more uses. A use is taken with a single database update before the
  account is made, so two people using a one-use link at the same moment cannot both get in. If the account
  cannot be made (Jellyfin down, name taken) the use is given back and the link still works.
- Expiry is 1 to 30 days (default 7). An expired or revoked code can't be used again; `revoke` stops a link at
  once, even while a signup through it is waiting on Jellyfin (that signup's use is not given back if it fails).
- The page's address holds the code. The page sends `Referrer-Policy: no-referrer`, so the code is not passed to
  the Jellyfin link on the last step. Anybody who sees the link (a shared chat, a browser history on a shared
  computer) can use it until it is spent: send it to one person, and revoke it if it went astray.

## Reusable links and your own codes

- `create --uses N` (1 to 1000) makes a link for a group. Each signup takes one use with a single `UPDATE ...
  WHERE uses_left > 0`, so N people signing up at the same moment get at most N accounts (tested: 25 at once on a
  3-use link made exactly 3). Anybody who has the link can use what is left of it, so keep N small and revoke it
  when the group is in.
- `import` adds codes you made yourself (to print on cards, or carried over from another tool). They must be 12 to
  64 letters, digits, `-` or `_`, not one character repeated, and new; anything else is refused with the line
  number and the reason, never echoed back. A code you make up is only as strong as how you made it: use a
  password generator, not words. `create` remains the safe default (96 random bits).

## Guessing codes

96 random bits cannot be guessed by trying. The limits are there to keep the server's load and logs sane:

- **Wrong codes and taken names:** 10 per address per hour, then every public API call from that address gets
  `429` for the rest of the hour (the right code too, so a lucky guess still waits). A "That name is taken" answer
  counts too, so somebody holding one code cannot use it to list the names on your server.
- **All public API calls:** 60 per address per minute.
- The tables keep at most 4096 addresses; the oldest is forgotten first.

Behind a reverse proxy every visitor arrives from the proxy's address. Set `LOMBO_INVITE_TRUST_PROXY=true`
**only** when the proxy sets `X-Forwarded-For` (it then counts the last address in that header, the one the proxy
added; every `X-Forwarded-For` line is read, so a second line a visitor sends cannot hide it). A last entry that is
not an IP address is ignored and the connection's own address counts, so no visitor text reaches the log. With
`TRUST_PROXY=true` and no proxy in front, a visitor can write any address in that header and dodge the limit.

**Without proper forwarded addresses, every visitor shares one address.** That happens behind a proxy with
`TRUST_PROXY=false`, and behind a tunnel (Cloudflare Tunnel, Tailscale Funnel, ngrok) or a proxy chain that does not
pass the visitor's address in the last `X-Forwarded-For` entry. Then one guesser, or one friend mistyping a name ten
times, locks **everybody** out of the join page for an hour (a restart clears it). Check the `[web]` lines of the
log: if they all show the same address, fix the forwarding before you send links.

The limits are per address, so they cannot stop a guesser with many addresses. A fail2ban or CrowdSec rule on
the `404` lines of the log (`POST /api/join -> 404`, `GET /api/join/{code} -> 404`) adds a longer ban.

## PIN strength and Jellyfin's lockout

The PIN becomes the account's Jellyfin password. A 6-digit PIN has a million possibilities, which is weak on its
own. What makes it workable is Jellyfin's **login lockout**: after a number of wrong passwords Jellyfin disables
the account until an admin turns it back on (Dashboard > Users > the user).

**Jellyfin 12.4 gives an account made through its API no lockout at all** (`LoginAttemptsBeforeLockout = -1`;
tested: eight wrong PINs, and the right one still signed in). So right after making the account this app sets
it to `LOCKOUT_AFTER` (default 3; tested: three wrong PINs and the account was disabled). If that step fails, the
signup still succeeds and the webhook says so; set it by hand then. `LOCKOUT_AFTER=0` leaves the account as
Jellyfin made it, which is only reasonable with long passwords. Accounts you made in the dashboard before may
have no lockout either: check them.

- Keep the lockout on, and keep Jellyfin itself behind HTTPS.
- A locked account stays locked until an admin enables it; tell your friends who to ask.
- `PIN_MIN_LENGTH` (4 to 12, default 6) raises the floor. `PIN_DIGITS_ONLY=false` allows full passwords (up to 64
  characters) for servers whose users don't sign in with a TV remote.
- Obvious PINs are refused: one digit repeated (`111111`) and runs up or down (`123456`, `987654`). Patterns such
  as `121212` are allowed on purpose; the rule is a nudge, not a guarantee.
- The lockout also lets anybody who knows a name lock that account out. That is Jellyfin's design, not this app's.

## What a new account can do

A new account starts with what Jellyfin 12.4 gives every account made through its API (read from a throwaway
12.4, `GET /Users/{id}` right after `POST /Users/New`):

| Policy field | Jellyfin's default | Means |
|---|---|---|
| `EnableAllFolders` | `true` | sees **every library**, including any you keep for yourself |
| `EnableContentDownloading` | `true` | can download files |
| `EnableRemoteAccess` | `true` | can sign in from outside your network |
| `EnablePublicSharing` | `true` | can make public share links |
| `EnableLiveTvAccess` | `true` | can watch live TV |
| `EnableMediaPlayback`, `EnableAudioPlaybackTranscoding`, `EnableVideoPlaybackTranscoding`, `EnablePlaybackRemuxing` | `true` | can play and transcode |
| `EnableSharedDeviceControl`, `EnableUserPreferenceAccess` | `true` | can control shared devices, change own settings |
| `SyncPlayAccess` | `CreateAndJoinGroups` | can start SyncPlay groups |
| `MaxActiveSessions`, `RemoteClientBitrateLimit` | `0` | no limit on sessions or remote bitrate |
| `IsHidden` | `true` | not shown on the sign-in screen |
| `LoginAttemptsBeforeLockout` | `-1` | **no lockout** (this app sets `LOCKOUT_AFTER`) |
| `IsAdministrator`, `EnableContentDeletion`, `EnableCollectionManagement`, `EnableLiveTvManagement` | `false` | |

To give friends less, set `LOMBO_INVITE_TEMPLATE_USER` to an ordinary account you set up for this (for example
`invite-template`: only the libraries friends should see, downloads off, a session limit; disable it so nobody signs
in with it). Each new account then gets a copy of its policy in one GET-modify-POST, except fields that stay the new
account's own: `IsAdministrator` (always false), `IsHidden`, `IsDisabled`, `LoginAttemptsBeforeLockout` (this app's
`LOCKOUT_AFTER` when it is not 0), `InvalidLoginAttemptCount` and the authentication and password-reset providers.
Tested on 12.4: a template with one library, downloads, sharing and live TV off and two sessions gave a new account
exactly that, enabled, with lockout 3.

- If the template user is missing when somebody signs up, the signup fails before any account is made (the link
  keeps working) rather than fall back to the defaults above. The same goes for a template user that is an
  administrator: its other rights (deleting media, controlling other people's sessions) would go to every new
  account. `doctor` fails in both cases.
- If setting the policy (the template and the lockout) fails after the account was made, the account is removed
  again (`DELETE /Users/{id}`), the use is given back and the visitor is asked to try again. If the removal fails
  too, the use stays spent and the webhook asks you to remove the account by hand: until then it has the defaults
  above.
- When Jellyfin answered the account creation with an error but the account turned up anyway, it might belong to
  somebody who picked the same name through another link at the same moment. Such an account is never removed and
  gets no picture, and the webhook asks you to check that the person can sign in.
- Only the policy is copied, not the template's display preferences or its library access by user id in other apps.

## Run it behind a reverse proxy with HTTPS

The server speaks plain HTTP and is built on Python's `http.server`, which is not made to face the internet on
its own. PINs cross the network in the signup request, so:

1. Keep the port private: `127.0.0.1:8097` outside Docker, or a container network with no published port (or a
   port published on `127.0.0.1` only). `doctor` warns when `BIND` is not loopback.
2. Put a reverse proxy that does HTTPS in front (Caddy, nginx, Traefik), and set `PUBLIC_URL` to the `https://`
   address. `doctor` warns when it is not `https`.
3. Only `/join/*`, `/static/*`, `/api/join*` and `/healthz` need to be public. Leave `/api/admin/*` off the
   public site (or don't set `ADMIN_TOKEN` and use the CLI).
4. Let the proxy add `X-Forwarded-For` and set `TRUST_PROXY=true` (above).

A Caddy example:

```
invite.example.com {
    @admin path /api/admin/*
    respond @admin 404
    reverse_proxy lombo-invite:8097
}
```

## The admin API

- Off until `ADMIN_TOKEN` is set (at least 24 characters, no spaces: `openssl rand -hex 32`). Off means `404`.
- `Authorization: Bearer <token>`, compared in constant time. Wrong or missing tokens: `401`; after 10 failures a
  minute from one address, `429` for that minute (the right token too).
- It can make, list and revoke links, not accounts. Whoever holds the token can make links, so it is as good
  as being able to make accounts. Never put it in a web page.

## What it refuses

- A body over 4096 bytes, a missing `Content-Length`, a content type other than `application/json`, anything
  but a JSON object with no duplicate keys and no `NaN`, fields of the wrong type or unknown fields.
- A code that is not 8 to 64 letters, digits, `-` or `_` (answered `404` without a database lookup).
- A name that is not 3 to 24 letters and digits, a name that starts with a reserved word (`admin1`, `jellyfin2`,
  `support1`; the words are `admin`, `administrator`, `root`, `jellyfin`, `guest`, `system`, `support`), an existing
  name in any case, or a look-alike of one (`Sarn` for `Sam`, `1ena` for `Lena`, `8ob` for `Bob`, any admin's name).
- A picture id that is not one of the pictures on offer (no file paths from the visitor are ever opened).
- Requests that stall: each read or write on a connection may wait at most 10 seconds, and the whole request
  (request line, headers and body) must arrive within 20 seconds however it is dripped; then the connection is
  dropped without an answer. Tested: 400 connections each sending a byte every 7 seconds were all gone after 21
  seconds. The listen backlog is 64; the compose example also caps the container's threads (`pids_limit`).
- Framing (`X-Frame-Options: DENY`, `frame-ancestors 'none'`), inline scripts and outside resources (a strict
  `Content-Security-Policy`), caching (`no-store`), and CORS (no `Access-Control-*` header is ever sent).
- Detail about failures: a Jellyfin problem is a generic `502`, a bug a generic `500`; the detail is only in the log.
- In the container (`compose.example.yaml`): a read-only root, all Linux capabilities dropped, no new privileges,
  128 MB of memory and 128 processes or threads at most, a non-root user.

## Your own look

The accent colour, the logo and your stylesheet are files served from this app (`/static/theme.css`,
`/static/logo`), never inline, so the Content-Security-Policy stays as strict as without them: no inline script or
style, nothing from another site. The accent colour must be `#rrggbb`. The logo must be a PNG, JPEG or SVG that
starts like one, 256 KB at most; an SVG is served as `image/svg+xml` with the same CSP and `nosniff`, so a script
inside it does not run even when the logo is opened on its own (tested in Chromium). `THEME_CSS` is your own file:
it can restyle anything on the page, so treat it like code (64 KB at most, UTF-8; `url()` only works for this app's
own files and `data:` images). The welcome text is plain text, set with `textContent`, so `<b>` shows as `<b>`.

## What it never logs

One line per request: the client address, the method, the route shape (`/join/{code}`, `/api/join/{code}`, with anything after
the code dropped too) and the status. Never a header, a body, a PIN or the admin token. A successful signup logs the code's first three
characters, so you can match it to `lombo-invite list`. The webhook messages name the new user (for a picture that
was not set) or the Jellyfin error (for a failed signup), never a PIN or a code.

## What it trusts

- **Jellyfin and its admin key**, completely.
- **The data folder**: whoever can write the SQLite file can make codes.
- **The picture folder**: files are read and sent as they are (PNG or JPEG by extension, 512 KB at most each).
- **The theme files** (`LOGO_FILE`, `THEME_CSS`) and the **template user**: whoever can change them changes the page
  or what new accounts can do.
- **The reverse proxy**, for HTTPS and, with `TRUST_PROXY=true`, for `X-Forwarded-For`.

## Limits of this design

- No accounts of its own, no sessions, no CAPTCHA. The code is the only key.
- Rate limits live in memory and start over when the app restarts; the guess limit is per address.
- A spent use that could not be given back (the app crashed between taking it and making the account) stays
  spent; make a new link.
- The per-address limits check and count in two steps, so a burst of parallel requests from one address can get a
  couple past the limit before it shuts (tested: 30 at once, 12 wrong codes answered instead of 10).
- If Jellyfin made the account but its answer never arrived, or it answered with an error other than "name taken",
  the app looks once more for a new user of that name;
  if that look fails too, the code is given back while the account exists. The friend then sees "That name is
  taken" on the next try and can sign in with the PIN they chose.
- One process: run one copy against one database file.
