---
name: install-into-my-stack
description: Help a user install LomboInvite next to their own Jellyfin and reverse proxy and verify it with doctor and a test link. Use when someone asks to set it up, install it, or add it to their compose file or server.
---

# Install LomboInvite into the user's setup

Ask one question at a time and use the answers; never assume a layout.

1. **How does the app reach Jellyfin?** Same compose project (`http://jellyfin:8096`), another project (join its
   network, see `compose.example.yaml`), or a LAN address.
2. **Which reverse proxy do they use, and at what address will friends open the page?** It must be HTTPS. That
   address is `LOMBO_INVITE_PUBLIC_URL`. Read `docs/security.md` with them before it goes on the internet.
3. **The API key:** Jellyfin Dashboard > API Keys, a new key just for this app. Never print or commit it.
4. **Write `.env`** from `.env.example` (git-ignored). Create the data folder and make it writable by uid 999.
   Ask about `SITE_NAME`, `JELLYFIN_PUBLIC_URL`, the PIN rule and `LOCKOUT_AFTER` (explain why the lockout matters).
   Ask which libraries friends should see: Jellyfin's defaults open every library, so suggest a disabled template
   user and `TEMPLATE_USER` (`docs/setup.md`). Offer the look settings (`docs/setup.md`, "Make it yours").
5. **Run `lombo-invite doctor`**, fix every `[FAIL]` (see `troubleshoot`), then `lombo-invite check`.
6. **The proxy:** forward the site to port 8097, keep `/api/admin/*` off it, set `TRUST_PROXY=true` only if the
   proxy sets `X-Forwarded-For`. Example in `docs/security.md`. Behind a tunnel, check that the `[web]` log lines show
   visitors' addresses, not one shared address (else one guesser locks everyone out for an hour).
7. **Try it:** `lombo-invite create --note test`, open the link in a private window, make a test account, sign in to
   Jellyfin with it, check its access in Dashboard > Users (it should match the template user), then delete it.

Say plainly that it was tested against Jellyfin 12.4 only and has had no independent security review.
