"""Where things are on the Earth: a GeoJSON geometry in longitude and latitude (WGS 84, RFC 7946).

A thing's ``geometry`` attribute is its shape: a point, a line, an area, or several of one. It can be the object or its text, and a
thing that only has ``latitude`` and ``longitude`` is a point. Lattice reads one coordinate system. Whoever loads a file in
another, such as a shapefile in feet of a state plane, converts it first.

Lattice serves the shapes as a FeatureCollection, with what is inside what and what depends on what between them. What is drawn
is a client's.
"""
from __future__ import annotations

import json
import math
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .store import Store

GEOMETRY, LATITUDE, LONGITUDE = "geometry", "latitude", "longitude"     # the attributes that say where a thing is
DEPTH = {"Point": 0, "MultiPoint": 1, "LineString": 1, "MultiLineString": 2, "Polygon": 2, "MultiPolygon": 3}
LEAST = {"LineString": 2, "MultiLineString": 2, "Polygon": 4, "MultiPolygon": 4}   # points in a line, and in a ring
MOST = 10000                    # points in one thing's shape


def _position(p: Any) -> list[float]:
    try:
        lon, lat = (float(v) for v in p[:2])
    except (TypeError, ValueError):
        raise ValueError("each position is a longitude and a latitude") from None
    if not (math.isfinite(lon) and math.isfinite(lat)):
        raise ValueError("a position's numbers have to be finite")
    if abs(lon) > 180 or abs(lat) > 90:
        raise ValueError(f"{lon:.10g}, {lat:.10g} is not a longitude and a latitude: convert it to WGS 84 first")
    return [lon, lat]


def _read(c: Any, depth: int, least: int, ring: bool) -> list:
    if not depth:
        return _position(c)
    if not isinstance(c, list) or not c:
        raise ValueError("its coordinates are not nested as its type needs")
    out = [_read(x, depth - 1, least, ring) for x in c]
    if depth == 1 and len(out) < least:
        raise ValueError(f"{'a ring' if ring else 'a line'} needs {least} positions or more")
    if depth == 1 and ring and out[0] != out[-1]:
        raise ValueError("a ring ends where it began")
    return out


def positions(coordinates: list) -> Iterator[list[float]]:
    """every position in a geometry's coordinates"""
    if coordinates and not isinstance(coordinates[0], list):
        yield coordinates
    else:
        for c in coordinates:
            yield from positions(c)


def geometry(value: Any) -> dict:
    """a GeoJSON geometry, as an object or its text -> {type, coordinates} without heights; ValueError says what is wrong"""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            raise ValueError("it is not JSON") from None
    if not isinstance(value, dict) or value.get("type") not in DEPTH:
        raise ValueError(f"a geometry's type is one of {', '.join(DEPTH)}")
    kind = value["type"]
    read = _read(value.get("coordinates"), DEPTH[kind], LEAST.get(kind, 1), "Polygon" in kind)
    if sum(1 for _ in positions(read)) > MOST:
        raise ValueError(f"it has more than {MOST:,} positions: simplify it first")
    return {"type": kind, "coordinates": read}


def _of(attributes: dict) -> dict:
    if attributes.get(GEOMETRY) is not None:
        return geometry(attributes[GEOMETRY])
    return {"type": "Point", "coordinates": _position([attributes.get(LONGITUDE), attributes.get(LATITUDE)])}


def _nearest(store: Store, ns: str, placed: set[str], hierarchies: Iterable[str]) -> Callable[..., str | None]:
    """a function that says which placed thing one is, or is in: the nearest one above it in any of the hierarchies"""
    above: dict[str, list[str]] = {}
    for name in hierarchies:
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


def site_map(store: Store, ns: str, of: Iterable[str] = ()) -> dict:
    """Everything that has a place, and which placed thing each of ``of`` is or is in.

    A FeatureCollection with a ``bbox``, whose features have the properties ``name``, ``kind``, the ``label`` and ``color`` of its sort
    or kind, and ``in``, the nearest thing above it that has a place too. Beside it are ``links``, each [from, to]: a failure of the first reaches the second, or something in it;
    ``of``, {id: id or None}; and ``problems``, [{entity, name, why}], for the places that can't be read."""
    features, problems, onto = [], [], store.ontology(ns)
    rows = {r["id"]: r for name in (GEOMETRY, LATITUDE) for r in store.with_attribute(ns, name)}
    for r in rows.values():
        try:
            shape = _of(attributes := json.loads(r["attributes"]))
        except ValueError as e:
            problems.append({"entity": r["id"], "name": r["name"], "why": str(e)})
            continue
        features.append({"type": "Feature", "id": r["id"], "geometry": shape,
                         "properties": {"name": r["name"], "kind": r["kind"], **onto.drawn_as(r["kind"], attributes)}})
    placed = {f["id"] for f in features}
    # A pad is in its field, and not in the gate it is reached through or the line its gas goes to.
    part = _nearest(store, ns, placed, [onto.physical] if onto.physical else [])
    other = _nearest(store, ns, placed, [n for n, h in onto.hierarchies.items() if h["contains"]])

    def near(eid: str) -> str | None:       # what is part of nothing with a place is at the nearest thing it hangs from
        return part(eid) or other(eid)

    for f in features:
        f["properties"]["in"] = part(f["id"], itself=False)
    links: dict[tuple[str, str], None] = {}
    for first, then in store.impact_links(ns) if placed else ():
        a, b = near(first), near(then)
        if a and b and a != b:
            links[a, b] = None
    at = [p for f in features for p in positions(f["geometry"]["coordinates"])]
    box = {"bbox": [min(p[0] for p in at), min(p[1] for p in at), max(p[0] for p in at), max(p[1] for p in at)]} if at else {}
    return {"type": "FeatureCollection", **box, "features": features, "links": [list(x) for x in links],
            "of": {i: near(live) if (live := store.follow(ns, i)) else None for i in of}, "problems": problems}
