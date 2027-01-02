"""What Lattice says about one thing, as the cards that every piece offers in one shape (Relay's docs/reference/cards.md):
where it is, what is in it, what it is connected to, and its details with the source of each. Whoever shows them, such as
Conn, needs to know nothing about Lattice.
"""
from __future__ import annotations

from .geometry import GEOMETRY, LATITUDE, LONGITUDE
from .ontology import Ontology
from .store import Store, _now_iso

MOST = 100    # rows in one card
DEEP = 1000   # parts read of one thing, to count and to sort them


def _words(name: str) -> str:
    """serial_number -> Serial number; a name with capitals of its own is left as it is"""
    said = str(name).replace("_", " ").strip()
    return said[:1].upper() + said[1:]


def _text(value) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(x for x in map(_text, value) if x)
    if isinstance(value, dict):
        return ", ".join(f"{_words(k)}: {t}" for k, v in value.items() if (t := _text(v)))
    return "" if value is None else str(value).strip()


def _to(eid: str) -> dict:
    return {"kind": "entity", "id": eid}


def _kind(onto: Ontology, kind: str | None) -> str:
    return (onto.kinds.get(kind or "") or {}).get("label") or _words(kind or "")


def _card(cid: str, title: str, rank: str, rows: list[dict], total: int | None = None) -> list[dict]:
    """The card, or none when it has nothing to say."""
    rows = [{k: v for k, v in r.items() if v not in (None, "")} for r in rows]
    return [{"id": cid, "title": title, "rank": rank, "rows": rows[:MOST], "total": max(total or 0, len(rows))}] if rows else []


def _where(S: Store, ns: str, onto: Ontology, eid: str) -> list[dict]:
    """What it is part of, once for each thing that holds it, in the words of the hierarchy that says so: the physical one before others."""
    rows: dict[tuple, dict] = {}
    for name, spec in sorted(onto.hierarchies.items(), key=lambda h: h[0] != onto.physical):
        if not spec["contains"]:  # such as what flows to it: that is a connection
            continue
        for path in S.path(ns, eid, name)["paths"]:
            above = [n for n in reversed(path[:-1]) if not n.get("cycle")]
            if above:
                row = {"label": spec["label"], "text": above[0]["name"] or above[0]["id"], "to": _to(above[0]["id"]),
                       "note": ", ".join(f"in {n['name'] or n['id']}" for n in above[1:])}
                rows.setdefault((row["to"]["id"], row["note"]), row)
    return list(rows.values())


def _inside(S: Store, ns: str, onto: Ontology, eid: str) -> tuple[list[dict], int, str]:
    """What is right under it in any hierarchy: what a person would go to before the readings, which are last. With how many that
    are, and the card's rank: readings alone are to look up, as what they say is on other cards."""
    found: dict[str, dict] = {}
    missed = 0
    for name in (n for n, spec in onto.hierarchies.items() if spec["contains"]):
        root = S.tree(ns, eid, name, depth=1, limit=DEEP)["roots"][0]
        found |= {c["id"]: c for c in root["children"]}
        missed = max(missed, root["more"])
    order = list(onto.kinds)
    parts = sorted(found.values(), key=lambda c: (
        onto.class_of(c["kind"]) == "reading", order.index(c["kind"]) if c["kind"] in order else len(order), (c["name"] or "").lower()))
    return [{"text": c["name"] or c["id"], "note": _kind(onto, c["kind"]), "to": _to(c["id"])} for c in parts], len(parts) + missed, \
        "know" if any(onto.class_of(c["kind"]) != "reading" for c in parts) else "reference"


def _connected(S: Store, ns: str, onto: Ontology, e: dict, shown: set[str]) -> list[dict]:
    """Its other relations now, both ways, without the things already ``shown`` as where it is and what is in it."""
    rows: dict[tuple, dict] = {}
    for r in S.neighbors(ns, e["id"], depth=1, at=_now_iso())["relations"]:
        out = r["from_entity"] == e["id"]
        end = "to" if out else "from"
        other, name, kind = r[f"{end}_entity"], r[f"{end}_name"], r[f"{end}_kind"]
        if other in shown or other == e["id"]:
            continue
        label = (onto.relations.get(r["type"]) or {}).get("label") or _words(r["type"])
        rows.setdefault((r["type"], out, other), {"label": label if out else f"{label} this", "text": name or other,
                                                  "note": _kind(onto, kind), "to": _to(other)})
    return sorted(rows.values(), key=lambda r: (r["label"], r["text"].lower()))


def _details(onto: Ontology, e: dict) -> list[dict]:
    """Each value with the source it is from, and what another source says instead. Then the records it is made of."""
    rows = [{"label": "Kind", "text": _kind(onto, e["kind"])}]
    for field, v in e["values"].items():
        if field in ("name", "kind", GEOMETRY, LATITUDE, LONGITUDE):  # where it is on the Earth is for a map to draw
            continue
        text = _text(v["value"])
        others = dict.fromkeys(f"{s['source']} says {t}" for s in v["said"] if field in e["conflicts"]
                               and (t := _text(s["value"])) and t != text)
        said = "; ".join([f"set by {v['by']}" if v.get("by") else v["source"], *others])
        rows.append({"label": _words(field), "text": text, "note": said, **({"tone": "warning"} if others else {})})
    rows += [{"label": f"In {m['source']}", "text": m["key"]} for m in e["members"]]
    return [r for r in rows if r["text"]]


def _short(cards: list[dict], name: str) -> list[dict]:
    """Names as people say them beside this thing: on the page of ``field/W-104``, ``field/PAD-1`` is *PAD-1*."""
    folder = name.rpartition("/")[0] + "/"
    if folder == "/":
        return cards
    for c in cards:
        for r in c["rows"]:
            r["text"] = r["text"].removeprefix(folder) or r["text"]
            if "note" in r:
                r["note"] = ", ".join(f"in {x[3:].removeprefix(folder)}" if x.startswith("in ") else x for x in r["note"].split(", "))
    return cards


def about(S: Store, ns: str, ref: str) -> list[dict]:
    """The cards about one thing."""
    onto, e = S.ontology(ns), S.entity(ns, ref, relations_limit=0)
    where, (inside, total, rank) = _where(S, ns, onto, e["id"]), _inside(S, ns, onto, e["id"])
    shown = {r["to"]["id"] for r in (*where, *inside)}
    near = [*_card("where", "Where it is", "know", where),
            *_card("inside", "What is in it", rank, inside, total),
            *_card("connected", "Connected to", "know", _connected(S, ns, onto, e, shown))]
    return [*_short(near, e["name"] or ""),
            *_card("details", "Details", "reference", _details(onto, e))]
