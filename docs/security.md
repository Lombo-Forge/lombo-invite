# Security notes

## Contents

- [What it is, and what it can do](#what-it-is-and-what-it-can-do)
- [Invite codes](#invite-codes)
- [Guessing codes](#guessing-codes)
- [PIN strength and Jellyfin's lockout](#pin-strength-and-jellyfins-lockout)
- [Run it behind a reverse proxy with HTTPS](#run-it-behind-a-reverse-proxy-with-https)
- [The admin API](#the-admin-api)
- [What it refuses](#what-it-refuses)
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
  (non-admin) Jellyfin account with a name and password of their choice. The new account gets Jellyfin's own
  defaults for new users; check those in Dashboard > Users before you send links.
- It never changes or deletes an existing account and never reads anyone's media.

## Invite codes

- 16 characters from Python's `secrets` module (96 random bits). Stored in plain text in the SQLite file, so
  protect that file like a password list of unused links (the data folder, mode set by your host).
- A code works **once**. It is spent with a single database update before the account is made, so two people
  using one link at the same moment cannot both get in. If the account cannot be made (Jellyfin down, name
  taken) the code is given back and the link still works.
- Expiry is 1 to 30 days (default 7). An expired or revoked code can't be used again; `revoke` stops a link at once.
- The page's address holds the code. The page sends `Referrer-Policy: no-referrer`, so the code is not passed to
  the Jellyfin link on the last step. Anybody who sees the link (a shared chat, a browser history on a shared
  computer) can use it until it is spent: send it to one person, and revoke it if it went astray.

## Guessing codes

96 random bits cannot be guessed by trying. The limits are there to keep the server's load and logs sane:

- **Wrong codes:** 10 per address per hour, then every public API call from that address gets `429` for the rest
  of the hour (the right code too, so a lucky guess still waits).
- **All public API calls:** 60 per address per minute.
- The tables keep at most 4096 addresses; the oldest is forgotten first.

Behind a reverse proxy every visitor arrives from the proxy's address. Set `LOMBO_INVITE_TRUST_PROXY=true`
**only** when the proxy sets `X-Forwarded-For` (it then counts the last address in that header, the one the proxy
added). With `TRUST_PROXY=true` and no proxy in front, a visitor can write any address in that header and dodge
the limit. With `TRUST_PROXY=false` behind a proxy, one guesser locks out everyone for an hour.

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
- A name that is not 3 to 24 letters and digits, a reserved word (`admin`, `root`, `jellyfin`, ...), an existing
  name in any case, or a look-alike of one (`Sarn` for `Sam`, `1ena` for `Lena`, any admin's name).
- A picture id that is not one of the pictures on offer (no file paths from the visitor are ever opened).
- Requests that stall: a connection that does not finish in 10 seconds is dropped.
- Framing (`X-Frame-Options: DENY`, `frame-ancestors 'none'`), inline scripts and outside resources (a strict
  `Content-Security-Policy`), caching (`no-store`), and CORS (no `Access-Control-*` header is ever sent).
- Detail about failures: a Jellyfin problem is a generic `502`, a bug a generic `500`; the detail is only in the log.

## What it never logs

One line per request: the client address, the method, the route shape (`/join/{code}`, `/api/join/{code}`) and
the status. Never a header, a body, a PIN or the admin token. A successful signup logs the code's first three
characters, so you can match it to `lombo-invite list`. The webhook messages name the new user (for a picture that
was not set) or the Jellyfin error (for a failed signup), never a PIN or a code.

## What it trusts

- **Jellyfin and its admin key**, completely.
- **The data folder**: whoever can write the SQLite file can make codes.
- **The picture folder**: files are read and sent as they are (PNG or JPEG by extension, 512 KB at most each).
- **The reverse proxy**, for HTTPS and, with `TRUST_PROXY=true`, for `X-Forwarded-For`.

## Limits of this design

- No accounts of its own, no sessions, no CAPTCHA. The code is the only key.
- Rate limits live in memory and start over when the app restarts; the guess limit is per address.
- A spent code that could not be given back (the app crashed between spending it and making the account) stays
  spent; make a new link.
- If Jellyfin made the account but its answer never arrived, the app looks once more for a new user of that name;
  if that look fails too, the code is given back while the account exists. The friend then sees "That name is
  taken" on the next try and can sign in with the PIN they chose.
- One process: run one copy against one database file.
