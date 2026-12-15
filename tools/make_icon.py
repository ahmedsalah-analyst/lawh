"""Generate Lawh's icon (SVG + multi-size ICO + PNG) from one geometry.

The letter ل is the real glyph outline of U+0644 from IBM Plex Sans Arabic Bold
(SIL Open Font License, bundled in lawh/ui/vendor/fonts), drawn over a faint 3x3
grid. The outline is stored here as path data so no font tooling is needed, and
the SVG and raster versions match exactly.
Run:  python tools/make_icon.py
"""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageDraw

ACCENT = "#0F766E"
OUT = Path(__file__).resolve().parent.parent / "lawh" / "ui" / "assets"

# uni0644 from IBM Plex Sans Arabic Bold, font units (1000/em, y up)
LAM = ("M316 -240Q177 -240 106.0 -168.5Q35 -97 35 34Q35 79 47.5 135.5Q60 192 82 245L178 217"
       "Q158 174 146.5 130.0Q135 86 135 54Q135 -9 172.5 -43.5Q210 -78 276 -78H356Q395 -78 422.0 -68.5"
       "Q449 -59 465.5 -37.5Q482 -16 489.5 18.5Q497 53 497 103V740H617V103Q617 -74 544.0 -157.0"
       "Q471 -240 316 -240Z")
LAM_BOUNDS = (35, -240, 617, 740)

RADIUS = 56
GRID = (40, 216)
GLYPH_HEIGHT = 168  # px in the 256 box


def _transform() -> tuple[float, float, float]:
    x0, y0, x1, y1 = LAM_BOUNDS
    s = GLYPH_HEIGHT / (y1 - y0)
    tx = 128 - (x0 + x1) / 2 * s
    ty = 128 + (y0 + y1) / 2 * s  # y is flipped
    return s, tx, ty


def svg() -> str:
    a, b = GRID
    t = (b - a) / 3
    lines = "".join(
        f'<line x1="{a + t * i:.1f}" y1="{a}" x2="{a + t * i:.1f}" y2="{b}"/>'
        f'<line x1="{a}" y1="{a + t * i:.1f}" x2="{b}" y2="{a + t * i:.1f}"/>'
        for i in (1, 2)
    )
    s, tx, ty = _transform()
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" role="img" aria-label="لوح">'
        f'<rect width="256" height="256" rx="{RADIUS}" fill="{ACCENT}"/>'
        '<g stroke="#FFFFFF" stroke-opacity=".22" stroke-width="6" fill="none">'
        f'<rect x="{a}" y="{a}" width="{b - a}" height="{b - a}" rx="12"/>{lines}</g>'
        f'<path transform="translate({tx:.3f} {ty:.3f}) scale({s:.5f} {-s:.5f})" fill="#FFFFFF" d="{LAM}"/>'
        "</svg>"
    )


def _flatten(d: str, steps: int = 24) -> list[tuple[float, float]]:
    """Absolute M/L/H/V/Q/Z path (as written by fontTools) -> list of points."""
    tokens = re.findall(r"[MLHVQZ]|-?\d+(?:\.\d+)?", d)
    pts: list[tuple[float, float]] = []
    cur = (0.0, 0.0)
    i = 0
    cmd = ""
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
            if cmd == "Z":
                continue
        nums = lambda n: [float(v) for v in tokens[i:i + n]]  # noqa: E731
        if cmd in "ML":
            cur = tuple(nums(2)); i += 2
            pts.append(cur)
        elif cmd == "H":
            cur = (float(tokens[i]), cur[1]); i += 1
            pts.append(cur)
        elif cmd == "V":
            cur = (cur[0], float(tokens[i])); i += 1
            pts.append(cur)
        elif cmd == "Q":
            cx, cy, x, y = nums(4); i += 4
            x0, y0 = cur
            for k in range(1, steps + 1):
                t = k / steps
                u = 1 - t
                pts.append((u * u * x0 + 2 * u * t * cx + t * t * x, u * u * y0 + 2 * u * t * cy + t * t * y))
            cur = (x, y)
        else:
            raise ValueError(f"unsupported path command {cmd}")
    return pts


def raster(size: int = 1024) -> Image.Image:
    k = size / 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, size - 1, size - 1), radius=RADIUS * k, fill=ACCENT)
    grid = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    g = ImageDraw.Draw(grid)
    a, b = GRID
    t = (b - a) / 3
    w = round(6 * k)
    line = (255, 255, 255, 56)
    g.rounded_rectangle((a * k, a * k, b * k, b * k), radius=12 * k, outline=line, width=w)
    for i in (1, 2):
        g.line(((a + t * i) * k, a * k, (a + t * i) * k, b * k), fill=line, width=w)
        g.line((a * k, (a + t * i) * k, b * k, (a + t * i) * k), fill=line, width=w)
    img = Image.alpha_composite(img, grid)
    s, tx, ty = _transform()
    poly = [((tx + x * s) * k, (ty - y * s) * k) for x, y in _flatten(LAM)]
    ImageDraw.Draw(img).polygon(poly, fill="white")
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "icon.svg").write_text(svg(), encoding="utf-8")
    small = raster(1024).resize((256, 256), Image.LANCZOS)
    small.save(OUT / "icon.png")
    small.save(OUT / "lawh.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", ", ".join(sorted(p.name for p in OUT.iterdir())))


if __name__ == "__main__":
    main()
