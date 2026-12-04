---
name: troubleshoot
description: Diagnose LomboInvite problems from doctor output, logs and what the friend sees on the join page. Use when the app fails to start, doctor shows FAIL, a link does not work, or a signup fails.
---

# Troubleshoot LomboInvite

Start with `lombo-invite doctor`, then `lombo-invite check`. The tables in `docs/troubleshooting.md` map each line
and each message on the page to its cause and fix. Common ones:

- **Exit 2, `[FAIL] settings: LOMBO_INVITE_X`:** fix that variable in `.env`, restart.
- **Jellyfin unreachable or `HTTP 401`:** wrong URL from inside the container (use the service name), or a bad key.
- **"This link doesn't work":** `lombo-invite list` shows whether it was used, revoked or expired. Make a new one.
- **"Too many tries" for everyone:** behind a proxy with `TRUST_PROXY=false`, all visitors share the proxy's
  address. Set it to true only when the proxy sets `X-Forwarded-For`. A restart clears the limits.
- **A signup failed with "Can't reach the server":** Jellyfin did not answer; the link still works. The log and the
  webhook have the Jellyfin error.
- **A friend can't sign in after a few tries:** the lockout disabled the account. Enable it in Dashboard > Users.

Logs: `docker compose logs --tail 100 lombo-invite`; look for `[FAIL]` and `[warn]`. Never ask the user to paste a
PIN, a full invite link or the API key.
