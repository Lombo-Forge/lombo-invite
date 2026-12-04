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
| `[FAIL] pictures: 0` | `AVATAR_DIR` is empty or every file was skipped. | See the `picture skipped` lines; or leave `AVATAR_DIR` empty for the built-in set. |
| `[warn] BIND 0.0.0.0:8097 ...` | Normal in a container. | Make sure the port is not published to the internet. |
| `[warn] PUBLIC_URL is not https` | PINs would cross the network unencrypted. | Put the HTTPS proxy in front and use its `https://` address. |

## What the friend sees

| The page says | Why | Fix |
|---|---|---|
| "This link doesn't work" | The code is used, revoked, expired or mistyped. | `lombo-invite list`; make a new link. |
| "Can't reach the server" with "Try again" | The app is down, or the proxy does not forward `/api/join`. | Check the proxy and the container. The link is fine. |
| "Too many tries. Wait a while" | 10 wrong codes in an hour, or 60 calls in a minute, from that address. | Behind a proxy without `TRUST_PROXY=true`, everyone shares one address; see [security.md](security.md#guessing-codes). Restarting the app clears it. |
| "That name is taken" | The name, or a look-alike (`Sarn` for `Sam`), exists. | Pick another. |
| "Can't reach the server right now" after pressing Create | Jellyfin did not answer. | The link still works; try again when Jellyfin is up. Your webhook says why. |
| Signed up, but cannot sign in after a few tries | The lockout disabled the account after wrong PINs. | Dashboard > Users > the user: enable it, and reset the password if they forgot it. |

## Logs

`docker compose logs --tail 100 lombo-invite`. One line per request (address, method, route, status), plus
`[FAIL]` and `[warn]` lines with the Jellyfin error. Codes and PINs are never logged. When you report a bug,
include `doctor` and `check` output with the key and URLs removed.
