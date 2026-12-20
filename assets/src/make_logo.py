"""Build the Lattice logo files: an edge-lit plotting board that fills the whole tile.

The mark belongs to the same family as Sigint's radar console and Relay's field switchboard: a 64px tile with
rounded corners and a jewel lamp in a chrome bezel at bottom right. ``board()`` draws the board in a worn plum
field case (chips, grime, rust streaks, three screws); the shipped mark, ``full_bleed()``, drops the case so the
board runs edge to edge. Lattice's instrument is an operations-room plotting board: an etched grid on smoked acrylic lit
from its edges (the lattice), a grease-pencil graph of entities and links, a violet lit hub, and two records
ringed in yellow as one (matching and merging). The lamp is the brand violet.

Run from the repo root: ``python assets/src/make_logo.py`` writes every SVG; ``--png`` also renders the PNGs
(needs Playwright with Chromium).
"""
from __future__ import annotations

import os
import re
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]

# The case: hull top, hull bottom, rim, mottle rgb, chip fill, chip edge, scratch, screw stroke.
CASE = ("#5a5064", "#221d29", "#8f839c", (.22, .18, .27), "#7d7488", "#c9c0d4", "#e6e0ee", "#8a7f96")
# The violet jewel (hub and lamp): highlight, body, shadow, glow.
LENS = ("#f3edff", "#9b7bf7", "#3b1f86", "#a98bff")

GRID = [11, 18, 25, 32, 39, 46, 53]          # x lines
GRIDY = [12, 19, 26, 33, 40, 47]             # y lines

# The graph: a lit hub, four plain entities, and two duplicate records ringed in yellow as one entity.
EDGES = [((18, 19), (32, 26)), ((18, 40), (32, 26)), ((32, 26), (46, 33)),
         ((32, 26), (42.5, 15)), ((18, 19), (18, 40)), ((46, 33), (39, 40)), ((18, 40), (39, 40))]
PLAIN = [(18, 19), (18, 40), (46, 33), (39, 40)]
DUPES = [(42.5, 15), (49.5, 15)]
HUB = (32, 26)


def _wear(c):
    top, bot, rim, mot, chip, chipe, scr, screw = c
    r, g, b = mot
    return f'''
    <filter id="grime" color-interpolation-filters="sRGB" x="0" y="0" width="100%" height="100%">
      <feTurbulence type="fractalNoise" baseFrequency="1.05" numOctaves="3" seed="23" result="n"/>
      <feColorMatrix in="n" type="matrix" values="0 0 0 0 .08  0 0 0 0 .07  0 0 0 0 .06  0 0 0 -1.6 1.15" result="d"/>
      <feComposite in="d" in2="SourceGraphic" operator="in"/>
    </filter>
    <filter id="mottle" color-interpolation-filters="sRGB" x="0" y="0" width="100%" height="100%">
      <feTurbulence type="fractalNoise" baseFrequency=".16" numOctaves="2" seed="41" result="n"/>
      <feColorMatrix in="n" type="matrix" values="0 0 0 0 {r}  0 0 0 0 {g}  0 0 0 0 {b}  0 0 0 -2.4 1.2" result="d"/>
      <feComposite in="d" in2="SourceGraphic" operator="in"/>
    </filter>'''


def board() -> str:
    """The full mark: the plotting board in its worn plum case (docs, README, app header, large tiles)."""
    c = CASE
    top, bot, rim, mot, chip, chipe, scr, screw = c
    lens = LENS
    p = []
    a = p.append
    a(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64" role="img" aria-label="Lattice logo: an edge-lit plotting board in a worn field case, a grease-pencil graph with two records ringed as one">
  <defs>
    <linearGradient id="hull" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{top}"/><stop offset="1" stop-color="{bot}"/></linearGradient>
    <linearGradient id="frame" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#c4c6cc"/><stop offset=".5" stop-color="#5c5f68"/><stop offset="1" stop-color="#1c1e24"/></linearGradient>
    <radialGradient id="acrylic" cx="50%" cy="45%" r="75%"><stop offset="0" stop-color="#1a1822"/><stop offset=".7" stop-color="#100f15"/><stop offset="1" stop-color="#07060c"/></radialGradient>
    <linearGradient id="edgeT" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{lens[3]}" stop-opacity=".4"/><stop offset="1" stop-color="{lens[3]}" stop-opacity="0"/></linearGradient>
    <linearGradient id="edgeB" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="{lens[3]}" stop-opacity=".35"/><stop offset="1" stop-color="{lens[3]}" stop-opacity="0"/></linearGradient>
    {_wear(c)}
    <filter id="rough"><feTurbulence type="fractalNoise" baseFrequency=".7" numOctaves="2" seed="17"/><feDisplacementMap in="SourceGraphic" scale="1.6"/></filter>
    <filter id="wax" x="-10%" y="-10%" width="120%" height="120%"><feTurbulence type="fractalNoise" baseFrequency="2.2" numOctaves="1" seed="9" result="n"/><feDisplacementMap in="SourceGraphic" in2="n" scale=".45" result="d"/><feTurbulence type="fractalNoise" baseFrequency="2.6" numOctaves="1" seed="4" result="g"/><feColorMatrix in="g" type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 -1.1 1.45" result="m"/><feComposite in="d" in2="m" operator="in"/></filter>
    <filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation=".9" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="blur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation=".7"/></filter>
    <clipPath id="tile"><rect width="64" height="64" rx="14"/></clipPath>
    <clipPath id="board"><rect x="9.4" y="9.4" width="45.2" height="40.2" rx="1.4"/></clipPath>
    <linearGradient id="rust" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6b3a12" stop-opacity=".75"/><stop offset="1" stop-color="#6b3a12" stop-opacity="0"/></linearGradient>
    <radialGradient id="nickel" cx="38%" cy="35%" r="70%"><stop offset="0" stop-color="#f2f2ea"/><stop offset=".55" stop-color="#8e9086"/><stop offset="1" stop-color="#34362e"/></radialGradient>
    <radialGradient id="lensV" cx="40%" cy="35%" r="65%"><stop offset="0" stop-color="{lens[0]}"/><stop offset=".4" stop-color="{lens[1]}"/><stop offset="1" stop-color="{lens[2]}"/></radialGradient>
    <radialGradient id="haloV"><stop offset="0" stop-color="{lens[3]}" stop-opacity=".7"/><stop offset="1" stop-color="{lens[3]}" stop-opacity="0"/></radialGradient>
    <linearGradient id="chrome" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#e4e1d4"/><stop offset=".5" stop-color="#7c7a6e"/><stop offset="1" stop-color="#2d2c26"/></linearGradient>
  </defs>

  <!-- painted steel field case -->
  <rect width="64" height="64" rx="14" fill="url(#hull)"/>
  <rect x=".75" y=".75" width="62.5" height="62.5" rx="13.25" fill="none" stroke="{rim}" stroke-opacity=".5" stroke-width="1.5"/>
  <g clip-path="url(#tile)">
    <rect width="64" height="64" fill="#000" filter="url(#mottle)" opacity=".95"/>
    <rect width="64" height="64" fill="#000" filter="url(#grime)" opacity=".6"/>
    <rect x="1.1" y="1.1" width="61.8" height="61.8" rx="13" fill="none" stroke="{chipe}" stroke-width="1.2" stroke-dasharray="1.2 3.4 4.5 1.8 7 3 2 5.5 3.5 2" stroke-opacity=".38" filter="url(#rough)"/>
    <!-- rust: a long streak off the top-right screw, a short one at the left edge, a stain along the bottom -->
    <path d="M57 8.2 Q57.8 15 56.9 24.5 L59 24.5 Q58.6 15 58.3 8.2 Z" fill="url(#rust)"/>
    <path d="M1.6 41 Q2.4 44.5 1.8 48 L3.4 48 Q3.6 44.5 3.1 41 Z" fill="url(#rust)" opacity=".6"/>
    <path d="M22 60.8 Q26 61.6 30.5 60.9 L31 64 L21.5 64 Z" fill="url(#rust)" opacity=".45"/>
    <!-- chipped paint: a big flake on the left, smaller ones at the top and right, bare metal edges -->
    <g fill="{chip}" stroke="{chipe}" stroke-opacity=".6" stroke-width=".3">
      <path d="M1.4 23.2 L3.2 22 L4.6 22.8 L5 25.6 L3.6 27.4 L1.6 26.9 Z"/><path d="M27.6 1.3 L30.4 1.6 L29.8 3.1 L27.9 2.7 Z"/>
      <path d="M47.2 1.8 L50.4 2.4 L49.6 3.7 L47.6 3.4 Z"/><path d="M61.2 44.2 L62.6 43.6 L62.7 47.9 L61.6 47.2 Z"/>
      <path d="M12.6 61.2 L15.9 60.6 L16.4 62.2 L13.6 62.6 Z"/><path d="M35.5 61.6 L37.4 61.1 L38.1 62.3 L36.2 62.7 Z"/>
      <path d="M61.6 15 L62.6 14.6 L62.7 17.6 L61.8 17.1 Z"/>
    </g>
    <!-- scratches: a long gouge across the left side, short scuffs elsewhere -->
    <g fill="none" stroke="{scr}" stroke-linecap="round" stroke-opacity=".42" stroke-width=".35">
      <path d="M2.2 33.5 L6.4 30.2 L7.6 29.9"/><path d="M2.8 35.6 L5.9 33.4"/><path d="M14 2.4 L20.5 3.4"/><path d="M38.5 2.2 L44.2 4.8"/>
      <path d="M60.4 26 L62 33.2"/><path d="M41 60.4 L47.6 58.6"/><path d="M8.8 52.6 L11.2 56.4"/>
    </g>
    <path d="M2.4 34.4 L6.6 31.1" fill="none" stroke="#0c0b10" stroke-linecap="round" stroke-opacity=".55" stroke-width=".7"/>
    <!-- a dent low on the left -->
    <path d="M3.2 47.6 A5.5 5.5 0 0 0 6.2 53.2" fill="none" stroke="#0b0a0f" stroke-opacity=".6" stroke-width="1.2" stroke-linecap="round"/>
    <path d="M2.2 48 A5.5 5.5 0 0 0 5.2 53.8" fill="none" stroke="{scr}" stroke-opacity=".28" stroke-width=".6" stroke-linecap="round"/>
  </g>

  <!-- screws -->
  <g fill="#15141a" stroke="{screw}" stroke-width=".6"><circle cx="6.5" cy="6.5" r="1.6"/><circle cx="57.5" cy="6.5" r="1.6"/><circle cx="6.5" cy="57.5" r="1.6"/></g>
  <path d="M5.7 5.5 L7.3 7.5 M57.5 5.4 V7.6 M5.5 58.1 L7.5 56.9" stroke="{screw}" stroke-width=".6"/>

  <!-- plotting board: smoked acrylic, edge-lit, in a riveted aluminum frame -->
  <rect x="9.4" y="9.8" width="46" height="41" rx="2" fill="#000" opacity=".55" filter="url(#blur)"/>
  <rect x="8.6" y="8.6" width="46.8" height="41.8" rx="2" fill="url(#acrylic)" stroke="url(#frame)" stroke-width="1.8"/>
  <g clip-path="url(#board)">
    <rect x="9" y="9" width="46" height="7" fill="url(#edgeT)"/>
    <rect x="9" y="44" width="46" height="6" fill="url(#edgeB)"/>
''')
    # etched grid: lines catch the edge light, brighter near the lit edges
    for x in GRID:
        a(f'    <path d="M{x} 9 V50" stroke="{lens[3]}" stroke-width=".4" stroke-opacity=".2"/>')
    for y in GRIDY:
        op = .34 if y in (12, 47) else .2
        a(f'    <path d="M9 {y} H55" stroke="{lens[3]}" stroke-width=".45" stroke-opacity="{op}"/>')
    # minor ticks at the frame edge
    a('    <g stroke="#e8e2ff" stroke-opacity=".35" stroke-width=".35">')
    for x in GRID:
        a(f'      <path d="M{x} 9.4 v1.4 M{x} 49.6 v-1.4"/>')
    for y in GRIDY:
        a(f'      <path d="M9.4 {y} h1.4 M54.6 {y} h-1.4"/>')
    a('    </g>')
    # grease-pencil graph (chinagraph wax, slightly rough)
    a('    <g filter="url(#wax)" fill="none" stroke-linecap="round" stroke-linejoin="round">')
    d = " ".join(f"M{p1[0]} {p1[1]} L{p2[0]} {p2[1]}" for p1, p2 in EDGES)
    a(f'      <path d="{d}" stroke="#f4ecd0" stroke-width="1.5" stroke-opacity=".9"/>')
    for (x, y) in PLAIN:
        a(f'      <circle cx="{x}" cy="{y}" r="2.6" fill="#120f1c" stroke="#f4ecd0" stroke-width="1.4"/>')
    # duplicate pair: two marks, lassoed in yellow as one entity
    for (x, y) in DUPES:
        a(f'      <circle cx="{x}" cy="{y}" r="2.2" fill="#120f1c" stroke="#f4ecd0" stroke-width="1.2"/>')
    a('      <rect x="38.3" y="10.9" width="15.4" height="8.4" rx="4.2" stroke="#ffcf3a" stroke-width="1.4" transform="rotate(-4 46 15)"/>')
    a('      <path d="M44.9 15 H47.1" stroke="#ffcf3a" stroke-width="1"/>')
    a('    </g>')
    # the hub: a lit marker in the brand violet
    hx, hy = HUB
    a(f'    <circle cx="{hx}" cy="{hy}" r="5.5" fill="url(#haloV)"/>')
    a(f'    <circle cx="{hx}" cy="{hy}" r="3.4" fill="url(#lensV)" stroke="#0b0912" stroke-width=".5" filter="url(#glow)"/>')
    a(f'    <ellipse cx="{hx-1}" cy="{hy-1.2}" rx="1.1" ry=".6" fill="#fff" opacity=".7" transform="rotate(-35 {hx-1} {hy-1.2})"/>')
    a('    <path d="M14 27 L24 31 M40 44 L48 41 M28 15 L35 17" stroke="#f4ecd0" stroke-opacity=".07" stroke-width="2.4" stroke-linecap="round" filter="url(#blur)"/>')
    # acrylic sheen + scuffs
    a('    <path d="M9 30 L30 9 L38 9 L9 38 Z" fill="#fff" opacity=".035"/>')
    a('    <path d="M13 45 L19 42.5 M44 46.5 L51 44" stroke="#fff" stroke-opacity=".14" stroke-width=".35" stroke-linecap="round"/>')
    a('  </g>')
    # frame rivets
    a('  <g fill="url(#nickel)" stroke="#12161b" stroke-width=".2">')
    for y in (11, 29.5, 48):
        a(f'    <circle cx="10.6" cy="{y}" r=".55"/><circle cx="53.4" cy="{y}" r=".55"/>')
    a('  </g>')
    a(f'''
  <!-- lamp: violet jewel in a knurled chrome bezel -->
  <g>
    <circle cx="57" cy="57" r="6.5" fill="url(#haloV)" clip-path="url(#tile)"/>
    <circle cx="57" cy="57" r="3.6" fill="#11120c"/>
    <circle cx="57" cy="57" r="3.3" fill="url(#chrome)"/>
    <circle cx="57" cy="57" r="3.3" fill="none" stroke="#1d1c17" stroke-width=".5" stroke-dasharray=".45 .45" opacity=".7"/>
    <circle cx="57" cy="57" r="2.4" fill="url(#lensV)"/>
    <path d="M54.6 57 H59.4 M57 54.6 V59.4 M55.3 55.3 L58.7 58.7 M58.7 55.3 L55.3 58.7" stroke="#000" stroke-opacity=".18" stroke-width=".3"/>
    <ellipse cx="56.2" cy="56.1" rx=".9" ry=".55" fill="#fff" opacity=".75" transform="rotate(-35 56.2 56.1)"/>
  </g>
</svg>
''')
    return "\n".join(p)


def full_bleed() -> str:
    """The shipped mark: the plotting board fills the whole tile, with no painted case or screws; the lamp stays.

    Built from ``board()``: the board's own frame, rivets and drop shadow come off, its clip opens up, and the
    instrument is scaled about its center so the smoked acrylic runs edge to edge under the tile's rounded corners.
    """
    svg = board().replace(" in a worn field case", " edge to edge")
    head, rest = svg.split("</defs>", 1)
    head = head.replace('<clipPath id="board"><rect x="9.4" y="9.4" width="45.2" height="40.2" rx="1.4"/></clipPath>',
                        '<clipPath id="board"><rect x="-20" y="-20" width="104" height="104"/></clipPath>')
    inst = rest[rest.index("<!-- plotting board"):rest.index("<!-- lamp")]
    lamp = rest[rest.index("<!-- lamp"):]
    inst = re.sub(r'<rect [^>]*opacity="\.55" filter="url\(#blur\)"/>', "", inst, count=1)
    inst = re.sub(r'<rect x="8\.6" y="8\.6" [^>]*stroke="url\(#frame\)" stroke-width="1\.8"/>', "", inst, count=1)
    inst = re.sub(r'<g fill="url\(#nickel\)" stroke="#12161b" stroke-width="\.2">.*?</g>', "", inst, flags=re.S)
    return head + f'''</defs>
  <!-- full bleed: the plotting board is the whole tile -->
  <rect width="64" height="64" rx="14" fill="url(#acrylic)"/>
  <g clip-path="url(#tile)">
    <g transform="translate(32 32) scale(1.34) translate(-32 -29.5)">
  {inst}
    </g>
    <rect x="-1" y="-1" width="66" height="66" rx="15" fill="none" stroke="#000" stroke-opacity=".55" stroke-width="3" filter="url(#blur)"/>
  </g>
  <rect x=".4" y=".4" width="63.2" height="63.2" rx="13.6" fill="none" stroke="#fff" stroke-opacity=".14" stroke-width=".8"/>
  {lamp}'''


def favicon() -> str:
    """A plain redraw for 16-32px: no wear, thicker strokes, the same graph, ring and lamp."""
    top = CASE[0]
    edges = " ".join(f"M{p1[0]} {p1[1]} L{p2[0]} {p2[1]}" for p1, p2 in [((16, 18), (32, 26)), ((16, 40), (32, 26)), ((32, 26), (48, 36)), ((32, 26), (40, 16)), ((16, 18), (16, 40))])
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64" role="img" aria-label="Lattice favicon: a plotting board with a graph and two records ringed as one">
  <rect width="64" height="64" rx="14" fill="#120f1c"/>
  <rect x=".6" y=".6" width="62.8" height="62.8" rx="13.4" fill="none" stroke="{top}" stroke-width="1.2"/>
  <path d="M4 11 H60 M4 45 H60" stroke="#a98bff" stroke-width="1.6" stroke-opacity=".45"/>
  <path d="{edges}" stroke="#f4ecd0" stroke-width="3" stroke-linecap="round"/>
  <g fill="#120f1c" stroke="#f4ecd0" stroke-width="2.6"><circle cx="16" cy="18" r="4"/><circle cx="16" cy="40" r="4"/><circle cx="48" cy="36" r="4"/></g>
  <rect x="35" y="10" width="19" height="12" rx="6" fill="#120f1c" stroke="#ffcf3a" stroke-width="2.6"/>
  <circle cx="41" cy="16" r="2.3" fill="#f4ecd0"/><circle cx="48" cy="16" r="2.3" fill="#f4ecd0"/>
  <circle cx="32" cy="26" r="5" fill="#9b7bf7" stroke="#f3edff" stroke-width="1.2"/>
  <circle cx="56.5" cy="56.5" r="5" fill="#9b7bf7" stroke="#d8d4c4" stroke-width="1.5"/>
</svg>
'''


def lockup_html(fg: str) -> str:
    font = (ROOT / "src/lattice/static/dm-sans-latin.woff2").as_uri()
    return (f"<html><head><style>@font-face{{font-family:'DM Sans';src:url('{font}');font-weight:100 1000}}"
            "html,body{margin:0;background:transparent}</style></head><body>"
            '<div id="l" style="display:inline-flex;align-items:center;gap:22px;padding:20px 24px">'
            + full_bleed().replace('width="64" height="64"', 'width="96" height="96"')
            + f"<span style=\"font:700 64px 'DM Sans';letter-spacing:-0.02em;color:{fg}\">lattice</span></div></body></html>")


# The board is opaque and reads on light and dark alike, so every full-size file is the same drawing.
SVGS = {
    "assets/logo.svg": full_bleed,
    "assets/logo-dark.svg": full_bleed,
    "assets/logo-light.svg": full_bleed,
    "assets/logo-tile.svg": full_bleed,
    "assets/logo-tile-small.svg": favicon,
    "docs/assets/logo.svg": full_bleed,
    "docs/assets/logo/mark-dark.svg": full_bleed,
    "docs/assets/logo/mark-light.svg": full_bleed,
    "src/lattice/static/logo.svg": full_bleed,
    "src/lattice/static/favicon.svg": favicon,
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
        for out, fg in (("assets/lockup-dark.png", "#f3f1ee"), ("assets/lockup-light.png", "#1c1917")):
            p = b.new_page(device_scale_factor=2)
            with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
                f.write(lockup_html(fg))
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
