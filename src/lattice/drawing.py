"""Drawings for the terminal console, in box characters: a hierarchy as a map, and one thing with what it
connects to.

Like :mod:`lattice.console`, it takes the API's JSON as it comes back and knows nothing of what the things are. A
drawing comes with where each thing is on it, so the console can move between them and take a click.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rich.cells import cell_len
from rich.text import Text

from .console import (
    ACCENT,
    ACCENT_SOFT,
    DIM,
    INK,
    WARN,
    _fit,
    _plural,
    by_thing,
    kind_color,
)

ABOVE, BELOW = ACCENT, WARN                 # the way up from the selected thing, and everything under it
UP, DOWN, LEFT, RIGHT = 1, 2, 4, 8          # the arms of a line's cell
LINES = {UP: "│", DOWN: "│", UP | DOWN: "│", LEFT: "─", RIGHT: "─", LEFT | RIGHT: "─", DOWN | RIGHT: "┌", DOWN | LEFT: "┐",
         UP | RIGHT: "└", UP | LEFT: "┘", UP | DOWN | RIGHT: "├", UP | DOWN | LEFT: "┤", LEFT | RIGHT | DOWN: "┬",
         LEFT | RIGHT | UP: "┴", UP | DOWN | LEFT | RIGHT: "┼"}
NAME = 32                                   # the longest name drawn whole
ROWS = 40                                   # open things from the top down until the map is about this tall
FEW, MANY = 12, 60                          # how many things are drawn under one, and under the selected one
GAP = 5                                     # columns between a level and the next, for the lines


@dataclass
class Spot:
    """where a thing is on a drawing: its row, first column and width"""
    id: str
    row: int
    col: int
    width: int


@dataclass
class Drawing:
    text: Text
    spots: list[Spot] = field(default_factory=list)     # top to bottom, left to right

    def at(self, col: int, row: int) -> str | None:
        """the thing at a cell, if there is one (a box is three rows tall, and its name is on the middle one)"""
        for near in (0, 1):
            for s in self.spots:
                if abs(s.row - row) == near and s.col <= col < s.col + s.width:
                    return s.id
        return None

    def stops(self) -> list[Spot]:
        """each thing once, where it comes first: what the arrow keys step through"""
        return [s for s in self.spots if self.spot(s.id) is s]

    def spot(self, eid: str | None) -> Spot | None:
        return next((s for s in self.spots if s.id == eid), None)


class Grid:
    """a canvas of character cells. Lines that share a cell join up; text covers them."""

    def __init__(self) -> None:
        self.chars: dict[tuple[int, int], tuple[str, str]] = {}
        self.arms: dict[tuple[int, int], tuple[int, str]] = {}

    def put(self, col: int, row: int, text: str, style: str) -> None:
        for i in range(cell_len(text)):         # kept whole: an emoji can be several characters in two columns
            self.chars[col + i, row] = ("" if i else text, style)

    def _arm(self, col: int, row: int, arms: int, style: str) -> None:
        self.arms[col, row] = (self.arms.get((col, row), (0, ""))[0] | arms, style)

    def across(self, a: int, b: int, row: int, style: str) -> None:
        """a line from column a to column b (a <= b); the last one drawn gives a shared cell its color"""
        for c in range(a, b + 1):
            self._arm(c, row, (LEFT if c > a else 0) | (RIGHT if c < b else 0), style)

    def down(self, col: int, a: int, b: int, style: str) -> None:
        a, b = min(a, b), max(a, b)
        for r in range(a, b + 1):
            self._arm(col, r, (UP if r > a else 0) | (DOWN if r < b else 0), style)

    def box(self, col: int, row: int, width: int, style: str) -> None:
        """a box three rows tall whose middle is row"""
        self.put(col, row - 1, "╭" + "─" * (width - 2) + "╮", style)
        self.put(col, row, "│", style)
        self.put(col + width - 1, row, "│", style)
        self.put(col, row + 1, "╰" + "─" * (width - 2) + "╯", style)

    def text(self) -> Text:
        cells = {at: (LINES.get(arms, " "), style) for at, (arms, style) in self.arms.items()}
        cells.update(self.chars)
        rows: dict[int, dict[int, tuple[str, str]]] = {}
        for (c, r), cell in cells.items():
            rows.setdefault(r, {})[c] = cell
        out = Text(no_wrap=True, end="")
        for r in range(max(rows, default=-1) + 1):
            if r:
                out.append("\n")
            run, last = "", ""
            for c in range(max(rows.get(r) or [-1]) + 1):
                ch, style = rows[r].get(c, (" ", ""))
                if style != last:
                    out.append(run, style=last)
                    run, last = "", style
                run += ch
            out.append(run, style=last)
        return out


def label(n: dict) -> str:
    """a thing's name on one line, or its id"""
    return " ".join((n.get("name") or "").split()) or n["id"]


def hang(way: list[dict], sub: dict) -> dict:
    """A tree on the way it sits at: each of ``way`` (from the top down, with its children) opens to the next, and the
    last to ``sub``. A thing that is in it already is marked seen, as Lattice does in a tree it sends."""
    ups = {n["id"] for n in way}

    def cut(n: dict) -> dict:
        if n["id"] in ups:
            return {"id": n["id"], "name": n.get("name"), "kind": n.get("kind"), "seen": True}
        return {**n, "children": [cut(k) for k in n["children"]]} if n.get("children") else n

    top = cut(sub)
    have = ups | {i for i, n in index(top).items() if not n.get("seen")}
    for n in reversed(way):
        kids = []
        for k in n.get("children") or []:
            if k["id"] == top["id"]:
                kids.append(top)
            elif k["id"] in have:
                kids.append({"id": k["id"], "name": k.get("name"), "kind": k.get("kind"), "seen": True})
            else:
                have.add(k["id"])
                kids.append(k)
        if top not in kids:                                  # past the children that were read
            kids.append(top)
        top = {**n, "children": kids, "children_total": max(n.get("children_total") or 0, len(kids))}
    return top


def index(top: dict) -> dict[str, dict]:
    """{id: node} for a tree, each thing where it is opened, not where it is only marked seen"""
    out: dict[str, dict] = {}
    todo = [top]
    while todo:
        n = todo.pop()
        if n["id"] not in out or out[n["id"]].get("seen"):
            out[n["id"]] = n
        todo += n.get("children") or []
    return out


def parents(top: dict) -> dict[str, list[str]]:
    """{id: the things it sits directly under}, nearest the top first"""
    out: dict[str, list[str]] = {top["id"]: []}
    level = [top]
    while level:
        for n in level:
            for k in n.get("children") or []:
                out.setdefault(k["id"], [])
                if n["id"] not in out[k["id"]]:
                    out[k["id"]].append(n["id"])
        level = [k for n in level for k in n.get("children") or []]
    return out


def _reach(start: str, step: Any) -> set[str]:
    seen: set[str] = set()
    todo = list(step(start))
    while todo:
        i = todo.pop()
        if i not in seen and i != start:
            seen.add(i)
            todo += step(i)
    return seen


def above(top: dict, eid: str) -> set[str]:
    """everything a thing sits under, through every parent"""
    ups = parents(top)
    return _reach(eid, lambda i: ups.get(i, []))


def below(top: dict, eid: str) -> set[str]:
    """everything drawn or listed under a thing"""
    nodes = index(top)
    return _reach(eid, lambda i: [k["id"] for k in nodes[i].get("children") or []])


def trail(top: dict, eid: str) -> list[str]:
    """one way down from the top to a thing: the shortest"""
    ways: dict[str, list[str]] = {top["id"]: [top["id"]]}
    level = [top]
    while level and eid not in ways:
        nxt = []
        for n in level:
            for k in n.get("children") or []:
                if k["id"] not in ways:
                    ways[k["id"]] = [*ways[n["id"]], k["id"]]
                    nxt.append(k)
        level = nxt
    return ways.get(eid, [eid])


def _fold(top: dict, eid: str) -> dict:
    """The part of a tree to draw: {id, node, kids, more}. The selected thing and the way to it are always open; the
    rest opens from the top down while there is room, and what stays closed has its count drawn instead."""
    way = trail(top, eid)
    nodes = index(top)

    def pick(n: dict) -> tuple[list[dict], int]:
        kids = n.get("children") or []
        cap = MANY if n["id"] == eid else FEW
        if len(kids) > cap:                                  # those that lead somewhere first, in the order they came
            on_way = set(way)
            best = sorted(range(len(kids)), key=lambda i: (kids[i]["id"] not in on_way, not kids[i].get("children_total"), i))
            kids = [kids[i] for i in sorted(best[:cap])]
        total = n.get("children_total")
        return kids, (total if total is not None else len(n.get("children") or [])) - len(kids)

    opened: dict[str, tuple[list[dict], int]] = {}
    for i in [*way, eid]:
        if i not in opened and nodes[i].get("children"):
            opened[i] = pick(nodes[i])
    rows = sum(len(k) for k, _ in opened.values())
    level, visited = [top], set()
    while level:
        nxt: list[dict] = []
        for n in level:
            if n.get("seen") or n["id"] in visited:
                continue
            visited.add(n["id"])
            if n["id"] not in opened and n.get("children"):
                kids, more = pick(n)
                if rows + len(kids) > ROWS:
                    continue
                opened[n["id"]] = (kids, more)
                rows += len(kids)
            nxt += opened.get(n["id"], ([], 0))[0]
        level = nxt

    def build(n: dict) -> dict:
        kids, more = ([], 0) if n.get("seen") else opened.get(n["id"], ([], 0))
        return {"node": n, "kids": [build(k) for k in kids], "more": more}
    return build(top)


def _tail(n: dict) -> str:
    """what follows a thing that isn't open: that it is drawn elsewhere, or how many are under it"""
    if n.get("seen"):
        return " ↻"
    return f" ▸ {n['children_total']}" if n.get("children_total") else ""


def _colors(top: dict, eid: str) -> Any:
    ups, downs = above(top, eid), below(top, eid)

    def color(i: str) -> str:
        return ABOVE if i == eid or i in ups else BELOW if i in downs else ""
    return color


def map_wide(top: dict, eid: str, info: dict | None = None) -> Drawing:
    """A hierarchy drawn from left to right, a thing with others under it as a box. ``eid`` is the selected thing."""
    tree, color, g = _fold(top, eid), _colors(top, eid), Grid()
    widths: dict[int, int] = {}

    def measure(t: dict, depth: int) -> None:
        n = t["node"]
        t["name"] = _fit(label(n), NAME)
        t["tail"] = "" if t["kids"] else _tail(n)
        t["width"] = cell_len(t["name"]) + cell_len(t["tail"]) + (6 if t["kids"] else 2)
        widths[depth] = max(widths.get(depth, 0), t["width"])
        for k in t["kids"]:
            measure(k, depth + 1)
        if not t["kids"]:
            t["height"] = 1
            return
        gaps = sum(1 for a, b in zip(t["kids"], t["kids"][1:]) if a["kids"] or b["kids"])
        t["inner"] = sum(k["height"] for k in t["kids"]) + gaps + (1 if t["more"] else 0)
        t["height"] = max(3, t["inner"])

    measure(tree, 0)
    cols = {0: 0}
    for d in range(1, max(widths) + 1):
        cols[d] = cols[d - 1] + widths[d - 1] + GAP
    spots: list[Spot] = []

    def place(t: dict, depth: int, row: int) -> int:
        """draw a thing and what is under it from row down -> the row its name is on"""
        n, col, kids = t["node"], cols[depth], t["kids"]
        line, chosen = color(n["id"]) or DIM, n["id"] == eid
        if not kids:
            mid, at = row, col
        else:
            r, mids = row + (t["height"] - t["inner"]) // 2, []
            for i, k in enumerate(kids):
                mids.append(place(k, depth + 1, r))
                r += k["height"] + (1 if i + 1 < len(kids) and (k["kids"] or kids[i + 1]["kids"]) else 0)
            if t["more"]:
                g.put(cols[depth + 1], r, f"… {t['more']} more", DIM)
            mid = min(max((mids[0] + mids[-1]) // 2, row + 1), row + t["height"] - 2)
            g.box(col, mid, t["width"], line)
            at, bus = col + 2, cols[depth + 1] - 3
            # colored lines last, so they win the cells they share with the others
            for k, m in sorted(zip(kids, mids), key=lambda km: ("", BELOW, ABOVE).index(_link(color, n, km[0]["node"]))):
                style = _link(color, n, k["node"]) or DIM
                g.across(col + t["width"], bus, mid, style)
                g.down(bus, mid, m, style)
                g.across(bus, cols[depth + 1] - 2, m, style)
        style = f"bold {INK} on {ACCENT_SOFT}" if chosen else (color(n["id"]) if not kids else "") or INK
        g.put(at, mid, "■", kind_color(n.get("kind") or "", info))
        g.put(at + 2, mid, t["name"], style)
        g.put(at + 2 + cell_len(t["name"]), mid, t["tail"], DIM)
        if not n.get("seen"):
            spots.append(Spot(n["id"], mid, col, t["width"]))
        return mid

    place(tree, 0, 0)
    return Drawing(g.text(), sorted(spots, key=lambda s: (s.row, s.col)))


def _link(color: Any, parent: dict, child: dict) -> str:
    """a line's color: the way up, what is below, or none"""
    a, b = color(parent["id"]), color(child["id"])
    if a == ABOVE and b == ABOVE:
        return ABOVE
    return BELOW if b == BELOW and a in (ABOVE, BELOW) else ""


def map_narrow(top: dict, eid: str, info: dict | None = None) -> Drawing:
    """The same map for a phone's width: a thing to a line, indented under what it sits under."""
    tree, color = _fold(top, eid), _colors(top, eid)
    out, spots, rows = Text(no_wrap=True, end=""), [], 0

    def row(t: dict, rail: Text, branch: str, line: str) -> None:
        nonlocal rows
        n, chosen = t["node"], t["node"]["id"] == eid
        if branch:
            out.append("\n")
        out.append_text(rail)
        out.append(branch, style=line or DIM)
        out.append("■ ", style=kind_color(n.get("kind") or "", info))
        name = _fit(label(n), NAME)
        out.append(name, style=f"bold {INK} on {ACCENT_SOFT}" if chosen else color(n["id"]) or INK)
        out.append("" if t["kids"] else _tail(n), style=DIM)
        if not n.get("seen"):
            spots.append(Spot(n["id"], rows, 0, 10_000))      # a tap anywhere on its line
        rows += 1
        below_it = Text() if not branch else rail + Text("   " if branch.startswith("└") else "│  ", style=DIM)
        for i, k in enumerate(t["kids"]):
            last = i == len(t["kids"]) - 1 and not t["more"]
            row(k, below_it, "└─ " if last else "├─ ", _link(color, n, k["node"]))
        if t["more"]:
            out.append("\n")
            out.append_text(below_it)
            out.append(f"└─ … {t['more']} more", style=DIM)
            rows += 1

    row(tree, Text(), "", "")
    return Drawing(out, spots)


def map_caption(top: dict, eid: str, outside: dict | None = None) -> Text:
    """What the map's colors say, in words: the way down to the selected thing, what is under it, and what the
    hierarchy leaves out"""
    nodes, way = index(top), trail(top, eid)

    def name(i: str) -> str:
        return label(nodes[i])
    out = Text()
    out.append("━ ", style=ABOVE)
    if len(way) == 1:
        out.append("at the top", style=DIM)
    else:
        out.append("above it  ", style=DIM)
        out.append(" › ".join(name(i) for i in way[:-1]), style=INK)
        others = [p for p in parents(top).get(eid, []) if p != way[-2]]
        if others:
            out.append("  and also under ", style=DIM)
            out.append(", ".join(name(i) for i in others), style=INK)
    under = below(top, eid)
    closed = any((nodes[i].get("children_total") or 0) > len(nodes[i].get("children") or []) for i in {eid, *under})
    out.append("\n")
    out.append("━ ", style=BELOW)
    if under or closed:
        kids = nodes[eid].get("children") or []
        shown = [name(k["id"]) for k in kids[:6]]
        out.append(f"below it  {len(under)}{' or more' if closed else ''}  ", style=DIM)
        out.append(", ".join(shown) + (", …" if len(kids) > 6 or len(under) > len(kids) else ""), style=INK)
    else:
        out.append("nothing below it", style=DIM)
    if outside:
        out.append("\n")
        out.append("Not in this hierarchy: " + ", ".join(f"{v['outside']} of {_plural(v['total'], k or 'thing')}"
                                                        for k, v in outside.items()), style=DIM)
    return out


# ---------------------------------------------------------------------------------------------- one thing

def links(res: dict) -> tuple[list[dict], list[dict]]:
    """The relations of a thing's neighbors (``GET .../entities/<id>/neighbors`` one hop out), as a drawing groups
    them -> (those that point at it, those it points at), each {type, things: [(node, when)], more}"""
    eid, ents = res["root"], {e["id"]: e for e in res["entities"]}
    found: dict[tuple[bool, str], list[tuple[str, dict]]] = {}
    for r in res.get("relations") or []:
        if r["from_entity"] == eid and r["to_entity"] != eid:
            found.setdefault((True, r["type"]), []).append((r["to_entity"], r))
        elif r["to_entity"] == eid and r["from_entity"] != eid:
            found.setdefault((False, r["type"]), []).append((r["from_entity"], r))
    into: list[dict] = []
    out: list[dict] = []
    for (away, typ), pairs in sorted(found.items()):
        things = sorted(((ents.get(i) or {"id": i}, when) for i, when in by_thing(pairs)),
                        key=lambda t: (t[0].get("kind") or "", label(t[0]).lower()))
        cap = FEW if len(found) > 1 else MANY
        (out if away else into).append({"type": typ, "things": things[:cap], "more": len(things) - len(things[:cap])})
    return into, out


def around_wide(res: dict, chosen: str, info: dict | None = None) -> Drawing:
    """A thing in the middle, what points at it on the left and what it points at on the right, each line named after
    its relation. ``chosen`` is the selected one of them."""
    g, spots = Grid(), []
    me = next((e for e in res["entities"] if e["id"] == res["root"]), {"id": res["root"]})
    into, out = links(res)

    def named(n: dict) -> str:
        return _fit(label(n), NAME)

    def height(groups: list[dict]) -> int:
        return sum(len(x["things"]) + (1 if x["more"] else 0) for x in groups) + max(0, len(groups) - 1)

    tall = max(height(into), height(out), 3)
    names = max([cell_len(named(n)) for x in into for n, _ in x["things"]]
                + [cell_len(f"… {x['more']} more") for x in into if x["more"]], default=0)
    dates = max((cell_len(when) + 2 for x in into for _, when in x["things"] if when), default=0)
    types = max((cell_len(x["type"]) for x in into), default=0)
    first = names + dates + 3                                       # the column of the left side's square
    bus = first + 3
    main = bus + types + 6
    box_at = main + 4 if into else 0
    width = cell_len(named(me)) + 6
    center = tall // 2

    def thing(n: dict, col: int, row: int, square: int) -> None:
        g.put(square, row, "■", kind_color(n.get("kind") or "", info))
        g.put(col, row, named(n), f"bold {INK} on {ACCENT_SOFT}" if n["id"] == chosen else INK)
        at = min(col, square)
        spots.append(Spot(n["id"], row, at, max(col + cell_len(named(n)), square + 1) - at))

    def side(groups: list[dict], left: bool, trunk: int, branch: int) -> None:
        """one side: a trunk beside the box, a named line for each relation, and its things on a branch"""
        row = (tall - height(groups)) // 2
        for x in groups:
            rows = range(row, row + len(x["things"]))
            mid = (rows[0] + rows[-1]) // 2
            g.down(trunk, center, mid, DIM)
            g.across(min(trunk, branch), max(trunk, branch), mid, DIM)
            for r, (n, when) in zip(rows, x["things"]):
                g.down(branch, mid, r, DIM)
                if left:
                    thing(n, first - 2 - cell_len(named(n)), r, first)
                    g.put(0, r, when, DIM)
                    g.across(first + 2, branch, r, DIM)
                else:
                    g.across(branch, branch + 2, r, DIM)
                    g.put(branch + 3, r, "▶", DIM)
                    thing(n, branch + 7, r, branch + 5)
                    g.put(branch + 9 + cell_len(named(n)), r, when, DIM)
            if x["more"]:
                g.put(first - 2 - cell_len(f"… {x['more']} more") if left else branch + 5, rows[-1] + 1, f"… {x['more']} more", DIM)
            g.put(min(trunk, branch) + 2, mid, f" {x['type']} ", ACCENT)
            row = rows[-1] + 2 + (1 if x["more"] else 0)

    if into:
        side(into, True, main, bus)
        g.across(main, main + 2, center, DIM)
        g.put(main + 3, center, "▶", DIM)
    g.box(box_at, center, width, ACCENT)
    thing(me, box_at + 4, center, box_at + 2)
    spots[-1] = Spot(me["id"], center, box_at, width)
    if out:
        trunk = box_at + width + 2
        g.across(box_at + width, trunk, center, DIM)
        side(out, False, trunk, trunk + max(cell_len(x["type"]) for x in out) + 5)
    return Drawing(g.text(), sorted(spots, key=lambda s: (s.row, s.col)))


def around_narrow(res: dict, chosen: str, info: dict | None = None) -> Drawing:
    """The same for a phone's width: a thing to a line, under the relation that joins it"""
    text, spots, rows = Text(no_wrap=True, end=""), [], 0
    me = next((e for e in res["entities"] if e["id"] == res["root"]), {"id": res["root"]})
    into, out = links(res)

    def thing(n: dict, before: str, when: str = "") -> None:
        text.append(before, style=DIM)
        text.append("■ ", style=kind_color(n.get("kind") or "", info))
        text.append(_fit(label(n), NAME), style=f"bold {INK} on {ACCENT_SOFT}" if n["id"] == chosen else INK)
        text.append(f"  {when}" if when else "", style=DIM)
        spots.append(Spot(n["id"], rows, 0, 10_000))

    thing(me, "")
    groups = [("→ ", x) for x in out] + [("← ", x) for x in into]
    for i, (arrow, x) in enumerate(groups):
        last = i == len(groups) - 1
        text.append("\n" + ("└─ " if last else "├─ "), style=DIM)
        text.append(arrow + x["type"], style=ACCENT)
        rows += 1
        rail = "   " if last else "│  "
        for j, (n, when) in enumerate(x["things"]):
            rows += 1
            thing(n, "\n" + rail + ("└─ " if j == len(x["things"]) - 1 and not x["more"] else "├─ "), when)
        if x["more"]:
            rows += 1
            text.append(f"\n{rail}└─ … {x['more']} more", style=DIM)
    return Drawing(text, spots)
