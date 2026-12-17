"""Terminal presentation for the ``lattice`` command: the startup banner.

Built on `rich <https://github.com/Textualize/rich>`_ and `pyfiglet <https://github.com/pwaller/pyfiglet>`_.
Colors follow the logo's Steel to violet ramp: the figlet title steps down it one line at a time, beside a
truss L drawn in box characters with its corner node in the strongest color.

rich drops color when stdout is not a terminal or ``NO_COLOR`` is set, and :func:`print_banner` prints nothing
at all off a terminal, so container logs stay clean.
"""
from __future__ import annotations

import sys

from rich.console import Console, Group
from rich.padding import Padding
from rich.table import Table
from rich.text import Text

# The same ramp as assets/src/make_logo.py: brushed steel, through cornflower blue, to violet.
RAMP = ["#dbe4ee", "#b4c3d3", "#8aa6c4", "#5b8fe0", "#4f74f0", "#6d5ff0", "#9b7bf7"]
INK = "#e5e7eb"
DIM = "#6b7280"

# The logo's truss L: chords, rungs and a zigzag brace, with the corner node (◉) as the hub.
TRUSS = [
    "●───●",
    "│ ╲ │",
    "●───●",
    "│ ╱ │",
    "●───●───●───●",
    "│ ╲ │ ╱ │ ╲ │",
    "◉───●───●───●",
]


def _ramp_at(i: int, j: int) -> str:
    """The ramp color for row i, column j of the truss: steel at the top left, violet at the bottom right."""
    width, height = max(map(len, TRUSS)), len(TRUSS)
    t = 0.5 * i / (height - 1) + 0.5 * j / (width - 1)
    return RAMP[round(t * (len(RAMP) - 1))]


def truss() -> Text:
    out = Text()
    for i, line in enumerate(TRUSS):
        for j, ch in enumerate(line):
            if ch == "◉":
                out.append(ch, style=f"bold {RAMP[-1]}")
            else:
                out.append(ch, style=("bold " if ch == "●" else "") + _ramp_at(i, j))
        if i < len(TRUSS) - 1:
            out.append("\n")
    return out


def _title_lines() -> list[str]:
    try:
        import pyfiglet

        art = pyfiglet.figlet_format("LATTICE", font="ansi_shadow", width=200)
    except Exception:  # pyfiglet missing or font not found: plain fallback
        return ["L A T T I C E"]
    return [ln.rstrip() for ln in art.splitlines() if ln.strip()]


def title() -> Text:
    lines = _title_lines()
    out = Text()
    for i, line in enumerate(lines):
        out.append(line, style=f"bold {RAMP[min(i + 1, len(RAMP) - 1)]}")
        if i < len(lines) - 1:
            out.append("\n")
    return out


def banner(subtitle: bool = True) -> Group:
    """The title block: truss L, LATTICE lettering and a one-line description."""
    from . import __version__

    head = Table.grid(padding=(0, 3))
    head.add_column(vertical="middle")
    head.add_column(vertical="middle")
    head.add_row(truss(), title())
    parts: list = [Padding(head, (1, 0, 0, 1))]
    if subtitle:
        sub = Text.assemble(("  ", ""), ("Registry of devices, sensors and entities", f"bold {INK}"),
                            (f"  ·  v{__version__}", DIM), "\n  ",
                            ("Home Assistant · Proxmox · things · connections · InfluxDB", DIM))
        parts.append(Padding(sub, (0, 0, 1, 1)))
    return Group(*parts)


def print_banner(console: Console | None = None) -> None:
    """Print the banner when stdout is a terminal; do nothing otherwise."""
    con = console or Console(highlight=False)
    if console is None and not sys.stdout.isatty():
        return
    con.print(banner())
