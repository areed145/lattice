"""``lattice edit``: what the console does by hand, for a script or for hundreds of things from a file."""
from __future__ import annotations

import argparse
from collections.abc import Callable
from typing import Any

THING_COLUMNS = ("thing", "id", "ref")
RELATION_COLUMNS = {"type", "from", "to", "valid_from", "valid_to"}
NULL = "null"                         # typed for a value: give the sources' value back


def _pairs(items: list[str], fail: Callable[[str], Exception]) -> dict[str, Any]:
    from .tui import parse_value
    out = {}
    for item in items:
        k, eq, v = item.partition("=")
        if not eq or not k:
            raise fail(f"{item}: use field=value (field={NULL} gives the sources' value back)")
        out[k] = parse_value(v)
    return out


def _table(path: str, fail: Callable[[str], Exception]) -> list[dict[str, str]]:
    from .cli import read_rows
    rows = [{k: v.strip() for k, v in r.items() if isinstance(v, str) and v.strip()} for r in read_rows(path, "rows", "csv", raw_csv=True)]
    rows = [r for r in rows if r]
    if not rows:
        raise fail(f"{path}: no rows")
    return rows


def changes(a: argparse.Namespace, fail: Callable[[str], Exception]) -> list[dict]:
    """what the arguments, or the file's rows, ask for"""
    from .tui import parse_value
    if a.action == "add":
        ids = {k: str(v) for k, v in _pairs(a.identifier or [], fail).items()}
        return [{"do": "add", "kind": a.kind, "name": a.name, "attributes": _pairs(a.values, fail), "identifiers": ids}]
    if a.action == "unrelate":
        return [{"do": "unrelate", "relation": r} for r in a.relations]
    if a.action == "correct":
        dates = {k: v for k, v in (("valid_from", a.valid_from), ("valid_to", a.valid_to)) if v is not None}
        return [{"do": "correct", "relation": a.relation, "attributes": _pairs(a.values, fail), **dates}]
    if a.file and (a.things if a.action == "retire" else a.args):
        raise fail("give a file, or the change itself, not both")
    if a.action == "retire":
        things = [_thing(r, a.file, i, fail) for i, r in enumerate(_table(a.file, fail), 2)] if a.file else a.things
        return [{"do": "retire", "thing": t, "parts": not a.no_parts} for t in things]
    if a.action == "set":
        if a.file:
            return [{"do": "set", "thing": _thing(r, a.file, i, fail), "fields": {
                k: parse_value(v) for k, v in r.items() if k not in THING_COLUMNS}} for i, r in enumerate(_table(a.file, fail), 2)]
        if len(a.args) < 2:
            raise fail("give a thing and field=value, or --file")
        return [{"do": "set", "thing": a.args[0], "fields": _pairs(a.args[1:], fail)}]
    if a.file:
        return [{"do": "relate", **{k: v for k, v in r.items() if k in RELATION_COLUMNS},
                 "attributes": {k: parse_value(v) for k, v in r.items() if k not in RELATION_COLUMNS}} for r in _table(a.file, fail)]
    if len(a.args) < 3:
        raise fail("give the relation's type, the thing it is from and the thing it goes to, or --file")
    return [{"do": "relate", "type": a.args[0], "from": a.args[1], "to": a.args[2], "attributes": _pairs(a.args[3:], fail),
             "valid_from": a.valid_from, "valid_to": a.valid_to}]


def _thing(row: dict[str, str], path: str, line: int, fail: Callable[[str], Exception]) -> str:
    ref = next((row[c] for c in THING_COLUMNS if c in row), None)
    if ref is None:
        raise fail(f"{path}, line {line}: the first column is thing: an id, source:key or scheme=value")
    return ref


def run(a: argparse.Namespace) -> int:
    from .cli import Fail, _client, _console, _dump, _who
    from .edit_views import edit_view, edits_table, retired_table
    lt, con = _client(a), _console()
    if a.action == "list":
        got = lt.edits(limit=a.limit)
        _dump(got) if a.json else con.print(edits_table(got["edits"]) if got["edits"] else "No edits yet.")
        return 0
    if a.action == "retired":
        rows = lt.retired()
        _dump(rows) if a.json else con.print(retired_table(rows) if rows else "Nothing was retired by hand.")
        return 0
    if a.action == "undo":
        res = lt.undo_edit(a.edit, by=_who(a))
        _dump(res) if a.json else con.print(f"Edit {a.edit} taken back.")
        return 0
    out = lt.edit(changes(a, Fail), by=_who(a), why=a.why or "", dry_run=a.dry_run)
    if a.json:
        _dump(out)
        return 0
    con.print(edit_view(out))
    if a.dry_run:
        con.print("Dry run: nothing changed.")
    else:
        con.print(f"Edit {out['id']}. `lattice edit undo {out['id']}` takes it back." if out["id"] else "It was so already: nothing changed.")
    return 0


def add_parser(add: Callable[..., argparse.ArgumentParser], conn: argparse.ArgumentParser, out: argparse.ArgumentParser, fmt: Any) -> None:
    p = add("edit", "change things and relations by hand: what holds over every source, and through every load",
            description="Change things and relations by hand. What you change holds over every source and through every load, is listed "
                        "with who and why, and can be taken back. A thing is an id, source:key or scheme=value. --file takes a CSV "
                        "file with one change a row; an empty cell leaves that value alone.")
    sub = p.add_subparsers(dest="action", metavar="<action>", required=True)

    def one(name: str, help: str) -> argparse.ArgumentParser:
        o: argparse.ArgumentParser = sub.add_parser(name, parents=[conn, out], formatter_class=fmt, help=help, description=help)
        o.add_argument("--by", help="who is changing it (default: your user name)")
        if name not in ("list", "retired", "undo"):
            o.add_argument("--why", help="a note kept with the edit")
            o.add_argument("--dry-run", action="store_true", help="change nothing: say what would change")
        return o

    o = one("set", f"set values on a thing: THING field=value ... (field={NULL} gives the sources' value back)")
    o.add_argument("args", nargs="*", metavar="THING field=value")
    o.add_argument("--file", help="a CSV file: a thing column, then a column for each field")
    o = one("add", "add a thing that no source knows")
    o.add_argument("kind")
    o.add_argument("name")
    o.add_argument("values", nargs="*", metavar="field=value")
    o.add_argument("--identifier", action="append", metavar="SCHEME=VALUE", help="what a source calls it, so the two join (repeatable)")
    o = one("relate", "relate two things: TYPE FROM TO field=value ...")
    o.add_argument("args", nargs="*", metavar="TYPE FROM TO")
    o.add_argument("--file", help="a CSV file with type, from and to columns, and optionally valid_from, valid_to and attributes")
    o.add_argument("--valid-from", metavar="DATE", help="since when")
    o.add_argument("--valid-to", metavar="DATE", help="until when")
    o = one("correct", "correct a relation's attributes or dates, over what its source says")
    o.add_argument("relation", type=int, help="its id")
    o.add_argument("values", nargs="*", metavar="field=value")
    o.add_argument("--valid-from", metavar="DATE", help="since when ('' for no date)")
    o.add_argument("--valid-to", metavar="DATE", help="until when ('' for no date)")
    o = one("unrelate", "take away relations that aren't so")
    o.add_argument("relations", nargs="+", type=int, metavar="ID")
    o = one("retire", "retire things that are gone for good, with their parts: no load brings them back")
    o.add_argument("things", nargs="*", metavar="THING")
    o.add_argument("--file", help="a CSV file with a thing column")
    o.add_argument("--no-parts", action="store_true", help="leave the things that are part of it")
    one("retired", "list the things people retired, and which a source still sends")
    o = one("list", "list the edits, newest first")
    o.add_argument("--limit", type=int, default=50)
    o = one("undo", "take an edit back, all of it")
    o.add_argument("edit", type=int, help="its number")
    p.set_defaults(fn=run)
