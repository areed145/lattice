"""Where things are on a map: a flat plan the ontology names, with a unit and no address on the Earth.

A thing's ``at`` attribute is its place: a point (``"120 45"``), a line (``"0 0, 80 0"``) or, when it ends where it began, an
outline (``"0 0, 20 0, 20 12, 0 12, 0 0"``). x goes right and y goes up, in the map's unit. Its ``map`` attribute says which
map that is, and may be left out when the ontology declares only one. A list of points works as well as the text.

Lattice serves the places, what is inside what, and what depends on what between them. What is drawn on it is a client's.
"""
from __future__ import annotations

import json
import math
from collections import deque
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .store import Store

AT, MAP = "at", "map"           # the attributes that hold a place
MOST = 500                      # points in one outline


def points(at: Any) -> list[list[float]]:
    """the points of a place -> [[x, y]]; ValueError says what is wrong with it"""
    if isinstance(at, str):
        at = [p.split() for p in at.split(",")]
    if isinstance(at, list) and at and not isinstance(at[0], list):
        at = [at]
    if not isinstance(at, list) or not at or len(at) > MOST:
        raise ValueError(f"a place is 1 to {MOST} points, such as 120 45 or 0 0, 80 0")
    out = []
    for p in at:
        try:
            x, y = (float(v) for v in p)
        except (TypeError, ValueError):
            raise ValueError(f"each point is two numbers, not {' '.join(map(str, p)) if isinstance(p, list) else p}") from None
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError("a point's numbers have to be finite")
        out.append([x, y])
    return out


def _nearest(store: Store, ns: str, placed: set[str]) -> Callable[[str], str | None]:
    """a function that says which placed thing one is, or is in: the nearest one above it in any hierarchy"""
    above: dict[str, list[str]] = {}
    for name in store.ontology(ns).hierarchies:
        for child, parent in store.links_of(ns, name):
            above.setdefault(child, []).append(parent)

    def near(eid: str, itself: bool = True) -> str | None:
        seen, todo = {eid}, deque([eid])
        while todo:
            i = todo.popleft()
            if i in placed and (itself or i != eid):
                return i
            for p in above.get(i, []):
                if p not in seen:
                    seen.add(p)
                    todo.append(p)
        return None

    return near


def maps(store: Store, ns: str, of: Iterable[str] = ()) -> dict:
    """Every map with the things on it, and which placed thing each of ``of`` is or is in.

    -> {maps: [{name, label, description, unit, things, links}], of: {id: id or None}, problems: [{entity, name, why}]}. A
    thing is {id, name, kind, points, in}, where ``in`` is the nearest thing above it on the same map. A link is [from, to]:
    a failure of the first reaches the second, or something in it."""
    onto, problems = store.ontology(ns), []
    on: dict[str, list[dict]] = {name: [] for name in onto.maps}
    where: dict[str, str] = {}
    for r in store.with_attribute(ns, AT) if on else ():
        attributes = json.loads(r["attributes"])
        name = attributes.get(MAP) or (next(iter(on)) if len(on) == 1 else None)
        try:
            if name not in on:
                raise ValueError(f"no map {name}" if name else "say which map its place is on")
            on[name].append({"id": r["id"], "name": r["name"], "kind": r["kind"], "points": points(attributes[AT])})
            where[r["id"]] = name
        except (TypeError, ValueError) as e:
            problems.append({"entity": r["id"], "name": r["name"], "why": str(e)})
    near = _nearest(store, ns, set(where))
    for things in on.values():
        for t in things:
            holder = near(t["id"], itself=False)
            t["in"] = holder if holder and where[holder] == where[t["id"]] else None
    links: dict[str, dict[tuple[str, str], None]] = {name: {} for name in on}
    for first, then in store.impact_links(ns) if where else ():
        a, b = near(first), near(then)
        if a and b and a != b and where[a] == where[b]:
            links[where[a]][a, b] = None
    return {"maps": [{"name": name, **onto.maps[name], "things": things, "links": [list(x) for x in links[name]]} for name, things in on.items()],
            "of": {i: near(live) if (live := store.follow(ns, i)) else None for i in of}, "problems": problems}
