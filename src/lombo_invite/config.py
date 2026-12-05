"""Settings, read once from environment variables (see .env.example and docs/architecture.md).

Every setting has a LOMBO_INVITE_ prefix so it never collides with another container's variables.
A bad value stops the app at start-up with a message that names the variable.
"""

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlparse

PREFIX = "LOMBO_INVITE_"
SETTINGS = (
    "JELLYFIN_URL",
    "JELLYFIN_API_KEY",
    "PUBLIC_URL",
    "JELLYFIN_PUBLIC_URL",
    "SITE_NAME",
    "BIND",
    "DB_FILE",
    "ADMIN_TOKEN",
    "AVATAR_DIR",
    "PIN_MIN_LENGTH",
    "PIN_DIGITS_ONLY",
    "LOCKOUT_AFTER",
    "TRUST_PROXY",
    "WEBHOOK_URL",
    "TEMPLATE_USER",
    "ACCENT_COLOR",
    "LOGO_FILE",
    "WELCOME_TEXT",
    "THEME_CSS",
)
LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml"}
MIN_TOKEN = 24


class ConfigError(Exception):
    """A setting is missing or invalid. The message says which one and what to do."""


@dataclass(frozen=True)
class Config:
    jellyfin_url: str
    jellyfin_api_key: str
    public_url: str
    jellyfin_public_url: str | None
    site_name: str
    bind: tuple[str, int]
    db_file: str
    admin_token: str | None
    avatar_dir: str | None
    pin_min_length: int
    pin_digits_only: bool
    lockout_after: int
    trust_proxy: bool
    webhook_url: str | None
    template_user: str | None = None
    accent_color: str | None = None
    logo_file: str | None = None
    welcome_text: str | None = None
    theme_css: str | None = None


def _truthy(value: str, name: str) -> bool:
    """Strict on/off: a typo such as TRUST_PROXY=treu is an error, never a silent 'off'."""
    word = value.strip().lower()
    if word in {"1", "true", "yes", "on"}:
        return True
    if word in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{PREFIX}{name} must be true or false (got {value!r})")


def _url(value: str, name: str, example: str) -> str:
    u = urlparse(value)
    if u.scheme not in {"http", "https"} or not u.netloc or u.query or u.fragment:
        raise ConfigError(f"{PREFIX}{name} must be a full URL such as {example} (got {value!r})")
    return value.rstrip("/")


def parse_bind(value: str) -> tuple[str, int]:
    """'ip:port' (or '[::1]:port') as (host, port). The host must be an IP address. Raises ConfigError."""
    host, sep, port_text = value.rpartition(":")
    host = host.strip("[]")
    try:
        ipaddress.ip_address(host)
        ok = bool(sep) and port_text.isdigit() and 1 <= int(port_text) <= 65535
    except ValueError:
        ok = False
    if not ok:
        raise ConfigError(f"{PREFIX}BIND must look like 127.0.0.1:8097 (an IP address, a colon, a port 1 to 65535)")
    return host, int(port_text)


def from_env(env: dict[str, str]) -> Config:
    def get(name: str, default: str = "") -> str:
        return (env.get(PREFIX + name) or default).strip()

    url = _url(get("JELLYFIN_URL"), "JELLYFIN_URL", "http://jellyfin:8096")
    key = get("JELLYFIN_API_KEY")
    if not key or key == "changeme":
        raise ConfigError(f"{PREFIX}JELLYFIN_API_KEY is not set. Create one in Jellyfin: Dashboard > API Keys.")
    public = _url(get("PUBLIC_URL"), "PUBLIC_URL", "https://invite.example.com")
    jf_public = (
        _url(get("JELLYFIN_PUBLIC_URL"), "JELLYFIN_PUBLIC_URL", "https://jellyfin.example.com")
        if get("JELLYFIN_PUBLIC_URL")
        else None
    )

    site = get("SITE_NAME", "Jellyfin")
    if len(site) > 40 or not site.isprintable():
        raise ConfigError(f"{PREFIX}SITE_NAME must be at most 40 printable characters")

    token = get("ADMIN_TOKEN") or None
    if token is not None and (len(token) < MIN_TOKEN or not token.isascii() or not token.isprintable() or " " in token):
        raise ConfigError(
            f"{PREFIX}ADMIN_TOKEN must be at least {MIN_TOKEN} visible ASCII characters with no spaces "
            "(make one with: openssl rand -hex 32), or empty to turn the admin API off"
        )

    try:
        pin_min = int(get("PIN_MIN_LENGTH", "6"))
    except ValueError:
        raise ConfigError(f"{PREFIX}PIN_MIN_LENGTH must be a whole number") from None
    if not 4 <= pin_min <= 12:
        raise ConfigError(f"{PREFIX}PIN_MIN_LENGTH must be between 4 and 12")

    try:
        lockout = int(get("LOCKOUT_AFTER", "3"))
    except ValueError:
        raise ConfigError(f"{PREFIX}LOCKOUT_AFTER must be a whole number") from None
    if not 0 <= lockout <= 20:
        raise ConfigError(f"{PREFIX}LOCKOUT_AFTER must be between 1 and 20, or 0 to leave Jellyfin's setting alone")

    webhook = get("WEBHOOK_URL") or None
    if webhook and urlparse(webhook).scheme not in {"http", "https"}:
        raise ConfigError(f"{PREFIX}WEBHOOK_URL must start with http:// or https:// (or be empty)")

    template = get("TEMPLATE_USER") or None
    if template and (len(template) > 64 or not template.isprintable()):
        raise ConfigError(f"{PREFIX}TEMPLATE_USER must be a Jellyfin user name (at most 64 printable characters)")

    accent = get("ACCENT_COLOR") or None
    if accent and not re.fullmatch(r"#[0-9A-Fa-f]{6}", accent):
        raise ConfigError(f"{PREFIX}ACCENT_COLOR must look like #e5a00d (a # and six hex digits), or be empty")

    logo = get("LOGO_FILE") or None
    if logo and "." + logo.rpartition(".")[2].lower() not in LOGO_TYPES:
        raise ConfigError(f"{PREFIX}LOGO_FILE must be a .png, .jpg, .jpeg or .svg file (or empty)")

    welcome = get("WELCOME_TEXT") or None
    if welcome and (len(welcome) > 300 or not welcome.isprintable()):
        raise ConfigError(f"{PREFIX}WELCOME_TEXT must be at most 300 printable characters on one line")

    return Config(
        jellyfin_url=url,
        jellyfin_api_key=key,
        public_url=public,
        jellyfin_public_url=jf_public,
        site_name=site,
        bind=parse_bind(get("BIND", "127.0.0.1:8097")),
        db_file=get("DB_FILE", "/data/invites.db"),
        admin_token=token,
        avatar_dir=get("AVATAR_DIR") or None,
        pin_min_length=pin_min,
        pin_digits_only=_truthy(get("PIN_DIGITS_ONLY", "true"), "PIN_DIGITS_ONLY"),
        lockout_after=lockout,
        trust_proxy=_truthy(get("TRUST_PROXY", "false"), "TRUST_PROXY"),
        webhook_url=webhook,
        template_user=template,
        accent_color=accent,
        logo_file=logo,
        welcome_text=welcome,
        theme_css=get("THEME_CSS") or None,
    )
