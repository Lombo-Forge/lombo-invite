"""The admin's own look: the accent colour, the logo and a stylesheet, read once when the server starts.

Everything reaches the page as a file from this app's own address (`/static/theme.css`, `/static/logo`), never
inline, so the strict Content-Security-Policy stays as it is. The welcome text is sent in the lookup's JSON and
shown with textContent.
"""

from dataclasses import dataclass
from pathlib import Path

from .config import LOGO_TYPES, Config

MAX_CSS = 64 * 1024
MAX_LOGO = 256 * 1024
MAGIC = {"image/png": (b"\x89PNG\r\n\x1a\n",), "image/jpeg": (b"\xff\xd8\xff",)}


class ThemeError(Exception):
    """A theme file is missing, too big or not what its name says. The message names the setting."""


@dataclass(frozen=True)
class Theme:
    css: bytes  # served at /static/theme.css, linked after join.css; empty: today's look
    logo: bytes | None  # served at /static/logo
    logo_type: str | None


def _read(path: str, setting: str, limit: int) -> bytes:
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise ThemeError(f"{setting} {path}: {e.strerror or e}") from None
    if len(data) > limit:
        raise ThemeError(f"{setting} {path}: larger than {limit // 1024} KB")
    return data


def load(cfg: Config) -> Theme:
    """Raises ThemeError."""
    parts = []
    logo, logo_type = None, None
    if cfg.accent_color:
        parts.append(f":root {{ --ember: {cfg.accent_color}; --ember-2: {cfg.accent_color}; }}\n")
    if cfg.logo_file:
        logo = _read(cfg.logo_file, "LOGO_FILE", MAX_LOGO)
        logo_type = LOGO_TYPES["." + cfg.logo_file.rpartition(".")[2].lower()]
        looks_right = logo.startswith(MAGIC[logo_type]) if logo_type in MAGIC else b"<svg" in logo[:4096]
        if not looks_right:
            raise ThemeError(f"LOGO_FILE {cfg.logo_file}: the file is not a {logo_type.split('/')[1].upper()} image")
        parts.append(".brand { display: block; background-image: url(logo); }\n")
    if cfg.theme_css:
        try:
            parts.append(_read(cfg.theme_css, "THEME_CSS", MAX_CSS).decode("utf-8"))
        except UnicodeDecodeError:
            raise ThemeError(f"THEME_CSS {cfg.theme_css}: not UTF-8 text") from None
    return Theme("".join(parts).encode(), logo, logo_type)
