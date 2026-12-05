# Troubleshooting

## Contents

- [Start with doctor](#start-with-doctor)
- [What the friend sees](#what-the-friend-sees)
- [Logs](#logs)

## Start with doctor

`docker compose exec lombo-invite lombo-invite doctor`. Each line says what failed.

| You see | It means | Fix |
|---|---|---|
| `[FAIL] settings: LOMBO_INVITE_X ...` (exit 2) | A setting is missing or invalid; the message names it. | Fix it in `.env` and restart. |
| `[FAIL] Jellyfin: GET /System/Info/Public: <urlopen error ...>` | The app cannot reach Jellyfin at that URL. | Inside a container, use the compose service name or the LAN address, not `localhost`. Check the shared network. |
| `[FAIL] Jellyfin: GET /System/Info: HTTP 401` | Jellyfin refused the key. | Make a new key (Dashboard > API Keys) and update `.env`. |
| `[FAIL] Jellyfin: GET /Users: HTTP 403` | The key cannot list users. | Use an API key from Dashboard > API Keys, not a user's token. |
| `[FAIL] database ...` | The data folder is missing or not writable. | `sudo chown 999 data` and check the volume in compose. |
| `[FAIL] template user 'X' not found` | `TEMPLATE_USER` names no account; signups fail (the link keeps working) until it exists. | Make the user, or fix the name, or empty the setting. |
| `[FAIL] template user 'X' is an administrator` | New accounts never copy admin rights, but an admin template is a mistake waiting to happen. | Use an ordinary (disabled) account. |
| `[warn] TEMPLATE_USER is empty` | New accounts get Jellyfin's defaults, which open every library. | Set a template user ([setup.md](setup.md#what-new-accounts-get-a-template-user)), or accept the defaults. |
| `[FAIL] look: LOGO_FILE ...` / `THEME_CSS ...` | The file is missing, too big, or not what its name says; `serve` will not start. | Check the mount and the file. |
| `[FAIL] pictures: 0` | `AVATAR_DIR` is empty or every file was skipped. | See the `picture skipped` lines; or leave `AVATAR_DIR` empty for the built-in set. |
| `[warn] BIND 0.0.0.0:8097 ...` | Normal in a container. | Make sure the port is not published to the internet. |
| `[warn] PUBLIC_URL is not https` | PINs would cross the network unencrypted. | Put the HTTPS proxy in front and use its `https://` address. |

## What the friend sees

| The page says | Why | Fix |
|---|---|---|
| "This link doesn't work" | The code is used (every use, for a shared link), revoked, expired or mistyped. | `lombo-invite list`; make a new link. |
| "Can't reach the server" with "Try again" | The app is down, or the proxy does not forward `/api/join`. | Check the proxy and the container. The link is fine. |
| "Too many tries. Wait a while" | 10 wrong codes or taken names in an hour, or 60 calls in a minute, from that address. | Behind a proxy without `TRUST_PROXY=true`, or a tunnel that does not pass the visitor's address, everyone shares one address; see [security.md](security.md#guessing-codes). Restarting the app clears it. |
| "That name is taken" | The name, or a look-alike (`Sarn` for `Sam`), exists. | Pick another. |
| "Can't reach the server right now" after pressing Create | Jellyfin did not answer. | The link still works; try again when Jellyfin is up. Your webhook says why. |
| Signed up, but cannot sign in after a few tries | The lockout disabled the account after wrong PINs. | Dashboard > Users > the user: enable it, and reset the password if they forgot it. |

## Logs

`docker compose logs --tail 100 lombo-invite`. One line per request (address, method, route, status), plus
`[FAIL]` and `[warn]` lines with the Jellyfin error. Codes and PINs are never logged. When you report a bug,
include `doctor` and `check` output with the key and URLs removed.
