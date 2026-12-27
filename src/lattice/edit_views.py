"""Edits in words and tables, the same for the command line and the console."""
from __future__ import annotations

import json
from typing import Any

from rich import box
from rich.console import Group
from rich.table import Table
from rich.text import Text

from .console import ACCENT, BAD, DIM, GOOD, INK, WARN, _when

STYLE = {"set": INK, "add": GOOD, "relate": GOOD, "correct": INK, "unrelate": WARN, "restore": INK, "retire": BAD}


def value_text(v: Any) -> str:
    """as it is typed: text as it is, and anything else as JSON"""
    return "nothing" if v in (None, "") else v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def _relation(c: dict) -> str:
    if "from" not in c:                                   # its source doesn't send it now
        return f"{c.get('source')}:{c.get('key')}"
    return f"{c['from'].get('name') or c['from']['thing']} {c['type']} {c['to'].get('name') or c['to']['thing']}"


def _fields(fields: dict) -> str:
    return ", ".join(f"{k} {value_text(f['was'])} → {value_text(f['now'])}" for k, f in fields.items())


def change_words(c: dict, plan: bool = False) -> str:
    """one change of an edit, in a line. plan: it isn't made yet"""
    name, do = c.get("name") or c.get("thing") or "", c["do"]
    if c.get("already"):
        return f"{name or _relation(c)}: so already"
    if do == "set":
        return f"{name}: {_fields(c['fields'])}" if c["fields"] else f"{name}: so already"
    if do == "add":
        return f"{'adds' if plan else 'added'} {name}" + (f" ({c['kind']})" if c.get("kind") else "") + (", which joined a thing that was there" if c.get("joined") else "")
    if do == "relate":
        return f"{_relation(c)}: added"
    if do == "correct":
        return f"{_relation(c)}: {_fields(c['fields']) or 'so already'}"
    if do == "unrelate":
        return f"{_relation(c)}: taken away"
    if do == "restore":
        return f"{_relation(c)}: back to what {c.get('source')} says"
    n = len(c.get("parts") or [])
    return f"{'retires' if plan else 'retired'} {name}" + (f" and {n} part{'s' * (n != 1)}" if n else "")


def edit_words(e: dict) -> str:
    """what an edit did, in a line: the first change, and how many more"""
    cs = e.get("changes") or []
    return "" if not cs else change_words(cs[0]) + (f", and {len(cs) - 1} more" if len(cs) > 1 else "")


def edit_view(out: dict, most: int = 40) -> Group:
    """what an edit did, or would do"""
    parts: list[Any] = []
    for c in out["changes"][:most]:
        parts.append(Text(change_words(c, plan=bool(out.get("dry_run"))), style=DIM if c.get("already") else STYLE[c["do"]]))
        if c["do"] == "retire":
            parts += [Text(f"  part: {p['name'] or p['thing']} ({p['kind'] or 'no kind'})", style=DIM) for p in c.get("parts") or []]
            parts += [Text(f"  {relation_words(r)}", style=DIM) for r in c.get("relations") or []]
    if len(out["changes"]) > most:
        parts.append(Text(f"… and {len(out['changes']) - most} more", style=DIM))
    parts += [Text(w, style=WARN) for w in out.get("warnings") or []]
    return Group(*parts)


def relation_words(r: dict) -> str:
    """a retired thing's relation, from its side"""
    other = r.get("name") or r.get("thing") or "?"
    return f"no longer {r['type']} {other}" if r.get("way") == "out" else f"{other}: no longer {r['type']} it"


def _columns(last: str, *cols: str) -> Table:
    """a table whose last column takes what is left, and wraps"""
    t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {INK}", pad_edge=False)
    for c in cols:
        t.add_column(c, no_wrap=True)
    t.add_column(last, overflow="fold", ratio=1)
    return t


def _day(at: float | None) -> str:
    return _when(at)[:10]


def edits_table(edits: list[dict]) -> Table:
    t = _columns("what", "edit", "when", "by")
    for e in edits:
        gone = bool(e.get("undone"))
        what = Text(edit_words(e), style=DIM if gone else INK)
        what.append((f"  {e['why']}" if e["why"] else "") + ("  (taken back)" if gone else ""), style=DIM)
        t.add_row(str(e["id"]), _day(e["at"]), e["by"], what)
    return t


def retired_table(rows: list[dict]) -> Table:
    t = _columns("why", "id", "name", "when", "by")
    for r in rows:
        why = Text(r["why"])
        still = ", ".join(sorted({x.split(":", 1)[0] for x in r["still_sent"]}))
        if still:
            why.append(("  " if r["why"] else "") + f"{still} still sends it", style=WARN)
        t.add_row(Text(r["id"], style=ACCENT), r["name"], _day(r["at"]), r["by"], why)
    return t
