#!/usr/bin/env python3
"""Draw the built-in profile pictures: 12 simple geometric PNGs, 256 x 256, standard library only.

    python3 scripts/make-avatars.py        writes src/lombo_invite/avatars/*.png

Each picture is a background colour and one shape, drawn with 3 x 3 supersampling for smooth edges. The output is
committed; run this again only after changing a shape or a colour. Released under the same licence as the app.
"""

import math
import struct
import zlib
from collections.abc import Callable
from pathlib import Path

SIZE = 256
SS = 3  # samples per pixel along each axis
OUT = Path(__file__).resolve().parent.parent / "src" / "lombo_invite" / "avatars"

Shape = Callable[[float, float], bool]  # (x, y) in -1..1, y down -> inside the shape


def disc(r: float, cx: float = 0, cy: float = 0) -> Shape:
    return lambda x, y: (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def ring(r1: float, r2: float) -> Shape:
    return lambda x, y: r1 * r1 <= x * x + y * y <= r2 * r2


def square(h: float) -> Shape:
    return lambda x, y: abs(x) <= h and abs(y) <= h


def diamond(h: float) -> Shape:
    return lambda x, y: abs(x) + abs(y) <= h


def triangle(h: float) -> Shape:
    # apex at the top, base at the bottom
    return lambda x, y: -0.75 * h <= y <= 0.75 * h and abs(x) <= (y + 0.75 * h) / 1.5


def stripes(n: int, width: float) -> Shape:
    return lambda x, y: ((x + y) * n / 2) % 1 < width and x * x + y * y <= 0.62


def cross(arm: float, h: float) -> Shape:
    return lambda x, y: (abs(x) <= arm and abs(y) <= h) or (abs(y) <= arm and abs(x) <= h)


def half_disc(r: float) -> Shape:
    return lambda x, y: x * x + y * y <= r * r and y >= 0


def two_discs(r: float, d: float) -> Shape:
    a, b = disc(r, -d, 0), disc(r, d, 0)
    return lambda x, y: a(x, y) != b(x, y)  # where they overlap is cut out


def checker(n: int, h: float) -> Shape:
    def inside(x: float, y: float) -> bool:
        if abs(x) > h or abs(y) > h:
            return False
        return (math.floor((x + h) * n / (2 * h)) + math.floor((y + h) * n / (2 * h))) % 2 == 0

    return inside


def nested_squares(h: float, step: float) -> Shape:
    return lambda x, y: max(abs(x), abs(y)) <= h and int(max(abs(x), abs(y)) / step) % 2 == 0


def chevron(w: float) -> Shape:
    # a V pointing up: the band between two V lines
    return lambda x, y: abs(x) <= 0.6 and 0 <= y - (abs(x) - 0.3) <= w


def hexrgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


PICTURES: list[tuple[str, str, str, Shape]] = [
    ("01-ember-disc", "#2c231a", "#ff6a1a", disc(0.55)),
    ("02-gold-ring", "#1f2a33", "#ffb347", ring(0.36, 0.62)),
    ("03-sky-square", "#e23d0f", "#f4ede3", square(0.45)),
    ("04-moss-diamond", "#2d4a3a", "#e8d9a8", diamond(0.68)),
    ("05-plum-peak", "#3b2340", "#ff9a6a", triangle(0.75)),
    ("06-sand-stripes", "#f0e2c8", "#7a3b1d", stripes(6, 0.5)),
    ("07-teal-cross", "#14444a", "#ffb347", cross(0.16, 0.6)),
    ("08-dusk-half", "#24304f", "#ff6a1a", half_disc(0.6)),
    ("09-coral-pair", "#5a1f1a", "#f4ede3", two_discs(0.4, 0.22)),
    ("10-slate-check", "#3a3f47", "#ffb347", checker(4, 0.5)),
    ("11-rust-frames", "#f4ede3", "#a3361a", nested_squares(0.62, 0.13)),
    ("12-night-chevron", "#101a2c", "#7fd1c0", chevron(0.24)),
]


def render(bg: str, fg: str, shape: Shape) -> bytes:
    b, f = hexrgb(bg), hexrgb(fg)
    rows = bytearray()
    n = SS * SS
    for py in range(SIZE):
        rows.append(0)  # filter type: none
        for px in range(SIZE):
            hits = 0
            for sy in range(SS):
                y = ((py + (sy + 0.5) / SS) / SIZE) * 2 - 1
                for sx in range(SS):
                    x = ((px + (sx + 0.5) / SS) / SIZE) * 2 - 1
                    hits += shape(x, y)
            t = hits / n
            rows += bytes(round(b[i] + (f[i] - b[i]) * t) for i in range(3))
    return png(SIZE, SIZE, bytes(rows))


def png(w: int, h: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    head = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # 8-bit RGB
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    for slug, bg, fg, shape in PICTURES:
        (OUT / f"{slug}.png").write_bytes(render(bg, fg, shape))
        print(f"wrote {slug}.png")


if __name__ == "__main__":
    main()
