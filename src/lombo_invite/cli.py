"""Command line. Talks to the outside world; core.py decides.

lombo-invite serve                          run the join page and the API (see docs/architecture.md)
lombo-invite create [--days N] [--uses N] [--note T]
                                            make an invite link (expires after N days, 1 to 30; works for
                                            --uses signups, 1 to 1000, default 1)
lombo-invite import FILE                    add your own codes: one per line, code[,days[,uses[,note]]]
lombo-invite list                           the latest invites, their status, uses and who joined
lombo-invite revoke ID                      stop an open invite from working
lombo-invite doctor                         check the settings and every connection; exit 1 on any failure
lombo-invite check                          show what the page would offer; changes nothing
"""

import argparse
import ipaddress
import os
import sqlite3
import sys
import time
from datetime import UTC, datetime

from . import __version__, avatars, core, theme
from .config import Config, ConfigError, from_env
from .jellyfin import Jellyfin, JellyfinError
from .store import Store


def when(ts: float | None) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d %H:%M UTC") if ts else "-"


def link(cfg: Config, code: str) -> str:
    return f"{cfg.public_url}/join/{code}"


def works(uses: int) -> str:
    return "works once" if uses == 1 else f"works for {uses} signups"


def create(cfg: Config, days: int, note: str, uses: int) -> int:
    if not 1 <= uses <= core.MAX_USES:
        print(f"[FAIL] --uses must be 1 to {core.MAX_USES}", file=sys.stderr)
        return 2
    inv = Store(cfg.db_file).create(note, days, time.time(), uses)
    print(link(cfg, inv.code))
    print(f"expires {when(inv.expires_at)} ({inv.days} days); {works(inv.uses)}")
    return 0


def import_file(cfg: Config, path: str) -> int:
    """Codes are never printed back: an added one shows its link, a refused one its line number and why."""
    entries: list[tuple[str, int, int, str]] = []
    lines: list[int] = []
    bad: list[tuple[int, str]] = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            try:
                entry = core.parse_import_line(line)
            except ValueError as e:
                bad.append((n, str(e)))
                continue
            if entry is not None:
                entries.append(entry)
                lines.append(n)
    added, refused = Store(cfg.db_file).import_codes(entries, time.time())
    for i, inv in added:
        print(f"line {lines[i - 1]}: added {inv.id}  {link(cfg, inv.code)}  ({inv.days} days; {works(inv.uses)})")
    problems = sorted(bad + [(lines[i - 1], why) for i, why in refused])
    for n, why in problems:
        print(f"line {n}: refused, {why}")
    print(f"added {len(added)}, refused {len(problems)}")
    return 1 if problems else 0


def listing(cfg: Config) -> int:
    rows = Store(cfg.db_file).listing(time.time())
    if not rows:
        print("No invites yet. Make one with: lombo-invite create")
    for r in rows:
        stamp = when(r["used_at"]) if r["status"] == "used" else when(r["expires_at"])
        extra = " ".join([*r["names"], link(cfg, r["code"]) if r["code"] else ""])
        line = f"{r['id']:>4}  {r['status']:<7}  {r['used']}/{r['uses']}  {stamp}  {r['note'] or '-'}  {extra}"
        print(line.rstrip())
    return 0


def revoke(cfg: Config, invite_id: int) -> int:
    if Store(cfg.db_file).revoke(invite_id, time.time()):
        print(f"revoked {invite_id}")
        return 0
    print(f"[FAIL] invite {invite_id} is not open", file=sys.stderr)
    return 1


def doctor(cfg: Config) -> int:
    jf = Jellyfin(cfg.jellyfin_url, cfg.jellyfin_api_key)
    ok = True

    def line(state: str, text: str) -> None:
        nonlocal ok
        ok = ok and state != "FAIL"
        print(f"[{state:^4}] {text}")

    try:
        info = jf.public_info()
        line("ok", f"Jellyfin reachable: {info.get('ServerName')} {info.get('Version')}")
        jf.info()
        line("ok", "API key accepted")
        users = jf.users()
        line("ok", f"user list readable: {len(users)} accounts")
        if cfg.template_user:
            t = next((u for u in users if (u.get("Name") or "").casefold() == cfg.template_user.casefold()), None)
            if t is None:
                line("FAIL", f"template user {cfg.template_user!r} not found: signups will fail until it exists")
            elif (t.get("Policy") or {}).get("IsAdministrator"):
                line("FAIL", f"template user {cfg.template_user!r} is an administrator: use an ordinary account")
            else:
                line("ok", f"template user {cfg.template_user!r}: new accounts get its library access and settings")
        else:
            line("warn", "TEMPLATE_USER is empty: new accounts get Jellyfin's defaults (every library, downloads)")
    except JellyfinError as e:
        line("FAIL", f"Jellyfin: {e}")
    try:
        store = Store(cfg.db_file)
        line("ok", f"database: {cfg.db_file} ({store.count_open(time.time())} open invites)")
    except (OSError, sqlite3.Error) as e:
        line("FAIL", f"database {cfg.db_file}: {e}")
    pictures, skipped = avatars.scan(cfg.avatar_dir)
    line("ok" if pictures else "FAIL", f"pictures: {len(pictures)} from {cfg.avatar_dir or 'the built-in set'}")
    for why in skipped:
        line("warn", f"picture skipped: {why}")
    try:
        look = theme.load(cfg)
        line("ok", f"look: {len(look.css)} bytes of theme CSS, {'a logo' if look.logo else 'no logo'}")
    except theme.ThemeError as e:
        line("FAIL", f"look: {e}")
    line("ok", f"webhook: {'set' if cfg.webhook_url else 'not set (failed signups are only logged)'}")
    line("ok", f"admin API: {'on' if cfg.admin_token else 'off (ADMIN_TOKEN is empty)'}")
    if not cfg.public_url.startswith("https://"):
        line("warn", "PUBLIC_URL is not https: PINs would cross the internet in clear text")
    host, port = cfg.bind
    if not ipaddress.ip_address(host).is_loopback:
        line("warn", f"BIND {host}:{port} is not loopback: keep the port off the internet, behind your proxy")
    return 0 if ok else 1


def check(cfg: Config) -> int:
    pictures, skipped = avatars.scan(cfg.avatar_dir)
    digits = "digits only" if cfg.pin_digits_only else "any characters"
    longest = core.MAX_PIN_DIGITS if cfg.pin_digits_only else core.MAX_PASSWORD
    print(f"links look like:  {cfg.public_url}/join/<code>")
    print(f"page says:        You're invited to {cfg.site_name}")
    print(f"PIN rule:         {cfg.pin_min_length} to {longest} characters, {digits}")
    lock = f"after {cfg.lockout_after} wrong PINs" if cfg.lockout_after else "left as Jellyfin sets it (none on 12.4)"
    print(f"lockout:          {lock}")
    print(f"names:            letters and digits, 3 to 24; none starting with {', '.join(sorted(core.RESERVED))}")
    print(f"template user:    {cfg.template_user or '(none: Jellyfin defaults for new accounts)'}")
    print(f"accent colour:    {cfg.accent_color or '(the built-in one)'}")
    print(f"logo:             {cfg.logo_file or '(none)'}")
    print(f"theme CSS:        {cfg.theme_css or '(none)'}")
    print(f"welcome text:     {cfg.welcome_text or '(none)'}")
    print(f"pictures:         {len(pictures)} ({', '.join(a.id for a in pictures) or 'none'})")
    for why in skipped:
        print(f"  skipped: {why}")
    print(f"listens on:       {cfg.bind[0]}:{cfg.bind[1]}")
    print(f"admin API:        {'on' if cfg.admin_token else 'off'}")
    print(f"after signing up: {cfg.jellyfin_public_url or '(no link to Jellyfin: JELLYFIN_PUBLIC_URL is empty)'}")
    try:
        print(f"open invites:     {Store(cfg.db_file).count_open(time.time())}")
    except (OSError, sqlite3.Error) as e:
        print(f"open invites:     unknown ({e})")
    return 0


def serve(cfg: Config) -> int:
    from .server import make_server

    srv = make_server(cfg, Store(cfg.db_file), Jellyfin(cfg.jellyfin_url, cfg.jellyfin_api_key))
    print(f"listening on {cfg.bind[0]}:{cfg.bind[1]}", file=sys.stderr, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


def main(argv: list[str] | None = None, env: dict[str, str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="lombo-invite", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    c = sub.add_parser("create")
    c.add_argument("--days", type=int, default=7)
    c.add_argument("--note", default="")
    c.add_argument("--uses", type=int, default=1)
    i = sub.add_parser("import")
    i.add_argument("file")
    sub.add_parser("list")
    r = sub.add_parser("revoke")
    r.add_argument("id", type=int)
    sub.add_parser("doctor")
    sub.add_parser("check")
    args = p.parse_args(argv)

    try:
        cfg = from_env(dict(os.environ) if env is None else env)
    except ConfigError as e:
        print(f"[FAIL] settings: {e}", file=sys.stderr)
        return 2

    try:
        if args.cmd == "serve":
            return serve(cfg)
        if args.cmd == "create":
            return create(cfg, args.days, args.note, args.uses)
        if args.cmd == "import":
            return import_file(cfg, args.file)
        if args.cmd == "list":
            return listing(cfg)
        if args.cmd == "revoke":
            return revoke(cfg, args.id)
        if args.cmd == "doctor":
            return doctor(cfg)
        return check(cfg)
    except (OSError, sqlite3.Error, UnicodeDecodeError, theme.ThemeError) as e:
        print(f"[FAIL] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
