"""Build the Lattice logo files: the gradient truss L in the Steel to violet colorway.

Run from the repo root: ``python assets/src/make_logo.py`` writes every SVG; ``--png`` also renders the PNGs
(needs Playwright with Chromium). The CLI banner in ``src/lattice/console.py`` uses the same ramp.
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]

# Steel to violet: a seven-step ramp. The mark's gradient takes steps 0, 3 and 6 on dark, deeper shades on light.
RAMP = ["#dbe4ee", "#b4c3d3", "#8aa6c4", "#5b8fe0", "#4f74f0", "#6d5ff0", "#9b7bf7"]
DARK = {"stops": [RAMP[0], RAMP[3], RAMP[6]], "node": "#181b1f"}
LIGHT = {"stops": ["#5b6b7d", "#2563eb", "#6d28d9"], "node": "#ffffff"}

# A truss L on 16px cells: two chords per arm, rungs, and a Warren zigzag through it.
N = {"a": (8, 8), "b": (24, 8), "c": (8, 24), "d": (24, 24), "e": (8, 40), "f": (24, 40), "g": (8, 56),
     "h": (24, 56), "i": (40, 40), "j": (40, 56), "k": (56, 40), "l": (56, 56)}
FRAME = [("a", "b"), ("a", "c"), ("c", "e"), ("e", "g"), ("b", "d"), ("d", "f"), ("g", "h"), ("h", "j"),
         ("j", "l"), ("f", "i"), ("i", "k"), ("k", "l"), ("c", "d"), ("e", "f"), ("f", "h"), ("i", "j")]
ZIG = ["a", "d", "e", "h", "i", "l"]
HUB = "g"  # the corner node, filled with the strongest color


def _edges() -> str:
    lines = " ".join(f"M{N[a][0]} {N[a][1]}L{N[b][0]} {N[b][1]}" for a, b in FRAME)
    return lines + " M" + " L".join(f"{N[k][0]} {N[k][1]}" for k in ZIG)


def _grad(gid: str, stops: list[str] | None, cls: bool = False) -> str:
    if cls:  # colors come from the stylesheet, so one file follows the system theme
        st = "".join(f'<stop offset="{i / 2:.1f}" class="s{i}"/>' for i in range(3))
    else:
        st = "".join(f'<stop offset="{i / 2:.1f}" stop-color="{c}"/>' for i, c in enumerate(stops))
    return f'<linearGradient id="{gid}" x1="8" y1="8" x2="56" y2="56" gradientUnits="userSpaceOnUse">{st}</linearGradient>'


def mark_body(gid: str, node: str, hub: str, small: bool = False) -> str:
    """The truss itself. ``small`` drops the hollow nodes and thickens the strokes so it survives 16-32px."""
    sw = 5 if small else 3.4
    out = f'<path d="{_edges()}" fill="none" stroke="url(#{gid})" stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round"/>'
    if not small:
        out += "".join(f'<circle cx="{x}" cy="{y}" r="3.8" {node} stroke="url(#{gid})" stroke-width="2.8"/>'
                       for k, (x, y) in N.items() if k != HUB)
    out += f'<circle cx="{N[HUB][0]}" cy="{N[HUB][1]}" r="{6.5 if small else 5.4}" {hub}/>'
    return out


def svg(inner: str, size: int = 64) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}" '
            f'role="img" aria-label="Lattice">{inner}</svg>\n')


def mark(theme: dict, small: bool = False) -> str:
    return svg(f"<defs>{_grad('t', theme['stops'])}</defs>"
               + mark_body("t", f'fill="{theme["node"]}"', f'fill="{theme["stops"][-1]}"', small))


def mark_adaptive() -> str:
    """One SVG that follows prefers-color-scheme (README, docs header, app header)."""
    d, l = DARK, LIGHT
    css = ("<style>" + "".join(f".s{i}{{stop-color:{c}}}" for i, c in enumerate(l["stops"]))
           + f".n{{fill:{l['node']}}}.h{{fill:{l['stops'][-1]}}}"
           + "@media (prefers-color-scheme: dark){" + "".join(f".s{i}{{stop-color:{c}}}" for i, c in enumerate(d["stops"]))
           + f".n{{fill:{d['node']}}}.h{{fill:{d['stops'][-1]}}}}}</style>")
    return svg(css + f"<defs>{_grad('t', None, cls=True)}</defs>" + mark_body("t", 'class="n"', 'class="h"'))


def tile(small: bool = False) -> str:
    """The mark in a brushed-steel app tile: favicon, touch icon, README badge."""
    defs = (_grad("t", DARK["stops"])
            + '<linearGradient id="plate" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3a414d"/>'
              '<stop offset=".5" stop-color="#232830"/><stop offset="1" stop-color="#15181d"/></linearGradient>'
            + '<linearGradient id="edge" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#c9d3de" stop-opacity=".7"/>'
              '<stop offset=".5" stop-color="#6b7685" stop-opacity=".3"/><stop offset="1" stop-color="#9b7bf7" stop-opacity=".6"/></linearGradient>')
    scale = ".78" if small else ".7"
    off = 7.04 if small else 9.6
    return svg(f"<defs>{defs}</defs>"
               '<rect x="1" y="1" width="62" height="62" rx="14" fill="url(#plate)" stroke="url(#edge)" stroke-width="1.5"/>'
               + ("" if small else '<path d="M6 7H58" stroke="#ffffff" stroke-opacity=".12" stroke-width="1"/>')
               + f'<g transform="translate({off} {off}) scale({scale})">'
               + mark_body("t", 'fill="#1f242b"', f'fill="{DARK["stops"][-1]}"', small) + "</g>")


def lockup_html(theme: dict, fg: str) -> str:
    font = (ROOT / "src/lattice/static/dm-sans-latin.woff2").as_uri()
    return (f"<html><head><style>@font-face{{font-family:'DM Sans';src:url('{font}');font-weight:100 1000}}"
            "html,body{margin:0;background:transparent}</style></head><body>"
            '<div id="l" style="display:inline-flex;align-items:center;gap:22px;padding:20px 24px">'
            + mark(theme).replace('width="64" height="64"', 'width="96" height="96"')
            + f"<span style=\"font:700 64px 'DM Sans';letter-spacing:-0.02em;color:{fg}\">lattice</span></div></body></html>")


SVGS = {
    "assets/logo.svg": mark_adaptive,
    "assets/logo-dark.svg": lambda: mark(DARK),
    "assets/logo-light.svg": lambda: mark(LIGHT),
    "assets/logo-tile.svg": tile,
    "assets/logo-tile-small.svg": lambda: tile(small=True),
    "docs/assets/logo.svg": mark_adaptive,
    "src/lattice/static/logo.svg": mark_adaptive,
    "src/lattice/static/favicon.svg": lambda: tile(small=True),
}
# PNG path -> (source svg, size); lockups are rendered from HTML
PNGS = {
    "assets/logo-dark-96.png": ("assets/logo-dark.svg", 96),
    "assets/logo-light-96.png": ("assets/logo-light.svg", 96),
    "assets/logo-tile-32.png": ("assets/logo-tile-small.svg", 32),
    "assets/logo-tile-180.png": ("assets/logo-tile.svg", 180),
    "assets/logo-tile-512.png": ("assets/logo-tile.svg", 512),
    "docs/assets/favicon.png": ("assets/logo-tile.svg", 180),
    "src/lattice/static/apple-touch-icon.png": ("assets/logo-tile.svg", 180),
    "src/lattice/static/favicon-32.png": ("assets/logo-tile-small.svg", 32),
}


def render_pngs() -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM") or None)
        for out, (src, size) in PNGS.items():
            p = b.new_page(viewport={"width": size, "height": size})
            body = (ROOT / src).read_text().replace('width="64" height="64"', f'width="{size}" height="{size}"')
            p.set_content(f"<html><body style='margin:0;background:transparent'>{body}</body></html>")
            p.screenshot(path=str(ROOT / out), omit_background=True, clip={"x": 0, "y": 0, "width": size, "height": size})
            p.close()
        for out, theme, fg in (("assets/lockup-dark.png", DARK, "#f3f1ee"), ("assets/lockup-light.png", LIGHT, "#1c1917")):
            p = b.new_page(device_scale_factor=2)
            with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
                f.write(lockup_html(theme, fg))
            p.goto(pathlib.Path(f.name).as_uri())
            p.evaluate("document.fonts.ready")
            os.unlink(f.name)
            p.locator("#l").screenshot(path=str(ROOT / out), omit_background=True)
            p.close()
        b.close()


if __name__ == "__main__":
    for path, fn in SVGS.items():
        (ROOT / path).write_text(fn())
    if "--png" in sys.argv:
        render_pngs()
