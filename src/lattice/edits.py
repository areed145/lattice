"""What people change by hand, kept so that it holds through every later load.

An **edit** is a list of changes made together: checked together, made in one transaction, listed with who made it and
why, and taken back by one undo. A change is one of:

  {do: set, thing, fields: {field: value}}                   values that win over every source; null gives theirs back
  {do: add, kind, name, attributes, identifiers, key}        a thing no source knows, as a record of the source ``hand``
  {do: relate, type, from, to, attributes, valid_from, valid_to}          a relation no source says
  {do: correct, relation, attributes, valid_from, valid_to}               other attributes or dates on a relation
  {do: unrelate, relation}                                   a relation that isn't so
  {do: restore, relation: {source, key}}                     what its source says of a relation, again
  {do: retire, thing, parts: true}                           a thing that is gone for good, with its parts

``relation`` is an id, or ``{source, key}``. Nothing a source sent is lost. A corrected relation keeps what its source says
beside it (``correction.said``), and a retired thing's records are set aside (``record_aside``); both follow their source's
later loads, so an undo gives back what the source says now, not what it said then.

What an edit changed is kept as steps, each one row before and after. An undo checks that every row is still as the edit
left it, and then puts back what was there before.
"""
from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any

from .errors import Invalid, NotFound

if TYPE_CHECKING:
    from .store import Store

HAND = "hand"                         # the source of what people add
SCHEMA = """
CREATE TABLE IF NOT EXISTS edit (id INTEGER PRIMARY KEY AUTOINCREMENT, ns TEXT, at REAL, by TEXT, why TEXT, changes TEXT,
  steps TEXT, undone REAL, undone_by TEXT);
CREATE INDEX IF NOT EXISTS edit_ns ON edit (ns, id);
CREATE TABLE IF NOT EXISTS record_aside (ns TEXT, source TEXT, key TEXT, entity TEXT, edit INTEGER, data TEXT,
  seq INTEGER, sent INTEGER DEFAULT 1, PRIMARY KEY (ns, source, key));
CREATE TABLE IF NOT EXISTS correction (ns TEXT, source TEXT, rkey TEXT, taken_away INTEGER DEFAULT 0, fields TEXT, said TEXT,
  ends TEXT, by TEXT, at REAL, PRIMARY KEY (ns, source, rkey));
"""
RECORD_COLUMNS = ("kind", "name", "identifiers", "attributes", "observed_at")
RELATION_COLUMNS = ("type", "a", "b", "attributes", "valid_from", "valid_to", "confidence")
CHANGES_MAX = 20000                   # in one edit


def _j(v: Any) -> str:
    return json.dumps(v, separators=(",", ":"), sort_keys=True, default=str)


def _date(name: str, v: Any) -> str | None:
    if v in (None, ""):
        return None
    if not re.match(r"^\d{4}(-\d\d(-\d\d([T ].*)?)?)?$", str(v)):
        raise Invalid(f"{name} {v!r}: a date, such as 2026-12-26")
    return str(v)


def has_ended(valid_to: str | None, now: datetime) -> bool:
    """an end date has passed. One that can't be read hasn't"""
    v = (valid_to or "").strip()
    if re.fullmatch(r"\d{4}(-\d\d)?", v):               # a year or a month ends when it is over
        return v < now.strftime("%Y-%m")[:len(v)]
    try:
        d = datetime.fromisoformat(v)
    except ValueError:
        return False
    return (d if d.tzinfo else d.replace(tzinfo=UTC)) <= now


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class DryRun(Exception):
    """ends the transaction of an edit that was only tried"""


class Edits:
    def __init__(self, store: Store):
        self.S = store
        self.does: dict[str, Callable[[str, dict, Run], dict]] = {
            "set": self._set, "add": self._add, "relate": self._relate, "correct": self._correct,
            "unrelate": self._unrelate, "restore": self._restore, "retire": self._retire}

    # ------------------------------------------------------------------ making, listing and undoing an edit
    def make(self, ns: str, changes: Any, by: str = "", why: str = "", dry_run: bool = False) -> dict:
        """Make every change, or none. -> {id, changes: what each did, warnings, resolve}. dry_run: say it, and change nothing"""
        S = self.S
        if not isinstance(changes, list) or not changes:
            raise Invalid("changes: a list of {do: set, add, relate, correct, unrelate, restore or retire, ...}")
        if len(changes) > CHANGES_MAX:
            raise Invalid(f"changes: at most {CHANGES_MAX} in one edit")
        out: dict = {}
        try:
            with S._deciding(ns):
                S.ensure_ns(ns, create=False)
                run = Run(by=by, why=why, at=time.time())
                cur = S.db.execute("INSERT INTO edit (ns, at, by, why) VALUES (?,?,?,?)", (ns, run.at, by, why))
                run.id = int(cur.lastrowid or 0)
                done, errors = [], []
                for i, c in enumerate(changes):
                    try:
                        if not isinstance(c, dict) or c.get("do") not in self.does:
                            raise Invalid(f"do: one of {', '.join(self.does)}")
                        if run.unresolved not in ("", c["do"]):       # what was added has no entity until then
                            self._resolve(ns, run)
                        done.append({"do": c["do"], **self.does[c["do"]](ns, c, run)})
                    except (Invalid, NotFound) as e:
                        errors.append((e, f"changes[{i}]: {e}" if len(changes) > 1 else str(e)))
                if errors:
                    kind = NotFound if all(isinstance(e, NotFound) for e, _ in errors) else Invalid
                    raise kind("; ".join(says for _, says in errors[:20]) + (f"; and {len(errors) - 20} more" if len(errors) > 20 else ""))
                resolved = self._resolve(ns, run)
                self._finish(ns, done, run)
                self._crowded(ns, run)
                out = {"id": run.id, "changes": done, "warnings": run.warnings, "resolve": resolved}
                if not run.steps:                                 # everything was so already
                    S.db.execute("DELETE FROM edit WHERE id=?", (run.id,))
                    out["id"] = None
                S.db.execute("UPDATE edit SET changes=?, steps=? WHERE id=?", (_j(done), _j(run.steps), run.id))
                if dry_run:
                    raise DryRun
        except DryRun:
            out.update(id=None, dry_run=True)
        except (Invalid, NotFound):                               # some of it may have been written, and is rolled back
            S._forget(ns)
            raise
        return out

    def _resolve(self, ns: str, run: Run) -> dict:
        run.unresolved = ""
        if not self.S.q("SELECT 1 FROM pending WHERE ns=? LIMIT 1", ns):          # only relations changed
            return {}
        return self.S.resolve(ns, cause={"what": "edit", "edit": run.id, "by": run.by, **({"why": run.why} if run.why else {})})

    def listed(self, ns: str, limit: int = 100, offset: int = 0) -> dict:
        """the edits, newest first. undone: when one was taken back"""
        S = self.S
        total = S.q("SELECT count(*) c FROM edit WHERE ns=?", ns)[0]["c"]
        rows = S.q("SELECT * FROM edit WHERE ns=? ORDER BY id DESC LIMIT ? OFFSET ?", ns, limit, offset)
        return {"total": total, "edits": [
            {"id": r["id"], "at": r["at"], "by": r["by"] or "", "why": r["why"] or "", "changes": json.loads(r["changes"] or "[]"),
             "undone": r["undone"], "undone_by": r["undone_by"]} for r in rows]}

    def undo(self, ns: str, eid: int, by: str = "") -> dict:
        """put back what an edit changed, all of it, unless something it changed was changed again since"""
        try:
            return self._undo(ns, eid, by)
        except (Invalid, NotFound):
            self.S._forget(ns)
            raise

    def _undo(self, ns: str, eid: int, by: str) -> dict:
        S = self.S
        with S._deciding(ns):
            row = S.q("SELECT * FROM edit WHERE ns=? AND id=?", ns, eid)
            if not row:
                raise NotFound(f"no edit {eid}")
            if row[0]["undone"]:
                raise Invalid(f"edit {eid} was taken back already")
            steps = json.loads(row[0]["steps"] or "[]")
            for s in reversed(steps):
                if self._now(ns, s) != s["now"]:
                    raise Invalid(f"edit {eid} can't be taken back: {self._about(s)} was changed again since{self._since(ns, eid, s)}")
                self._put(ns, s)
            self.repoint(ns)                              # a record that a relation named can be gone, with its thing still there,
            self.follow_renames(ns)                       # or have another key
            S.db.execute("UPDATE edit SET undone=?, undone_by=? WHERE id=?", (time.time(), by, eid))
            res = (S.resolve(ns, cause={"what": "edit undone", "edit": eid, "by": by})
                   if S.q("SELECT 1 FROM pending WHERE ns=? LIMIT 1", ns) else {})
        return {"undone": eid, "resolve": res}

    # ------------------------------------------------------------------ steps: one row, before and after
    def _step(self, ns: str, run: Run, what: str, key: list, write: Callable[[], Any]) -> None:
        """write one row, and keep how it was and how it is now"""
        s: dict = {"what": what, "key": key}
        s["was"] = self._now(ns, s)
        write()
        s["now"] = self._now(ns, s)
        if s["was"] != s["now"]:
            run.steps.append(s)

    def _now(self, ns: str, s: dict) -> Any:
        """the row a step is about, as an undo compares it: without what a source may have changed since"""
        S, (a, b) = self.S, s["key"]
        if s["what"] == "value":
            r = S.q("SELECT value, by, at FROM override WHERE ns=? AND entity=? AND field=?", ns, a, b)
            return dict(r[0]) if r else None
        if s["what"] == "record":
            r = S.q(f"SELECT {', '.join(RECORD_COLUMNS)} FROM record WHERE ns=? AND source=? AND key=?", ns, a, b)
            return dict(r[0]) if r else None
        if s["what"] == "aside":
            r = S.q("SELECT edit FROM record_aside WHERE ns=? AND source=? AND key=?", ns, a, b)
            return r[0]["edit"] if r else None
        if s["what"] == "relation":                       # its ends can have moved to another record of the same thing
            r = S.q("SELECT type, attributes, valid_from, valid_to, by FROM relation WHERE ns=? AND source=? AND rkey=?", ns, a, b)
            return dict(r[0]) if r else None
        r = S.q("SELECT taken_away, fields, by, at FROM correction WHERE ns=? AND source=? AND rkey=?", ns, a, b)
        return dict(r[0]) if r else None

    def _put(self, ns: str, s: dict) -> None:
        """write the row a step found"""
        S, (a, b), was = self.S, s["key"], s["was"]
        if s["what"] == "value":
            self._write_value(ns, a, b, was)
        elif s["what"] == "record":                       # only what people added: a source's records are set aside, not removed
            if was is None:
                self._unused(ns, f"{a}:{b}")
                S.delete_record(ns, a, b, resolve=False)
        elif s["what"] == "aside":
            if S.q("SELECT 1 FROM record WHERE ns=? AND source=? AND key=?", ns, a, b):
                raise Invalid(f"{a} calls another thing {b} now, so this one can't come back under that key")
            row = S.q("SELECT data, seq FROM record_aside WHERE ns=? AND source=? AND key=?", ns, a, b)[0]
            S.db.execute("DELETE FROM record_aside WHERE ns=? AND source=? AND key=?", (ns, a, b))
            S.put_records(ns, [{"key": b, **json.loads(row["data"])}], source=a, resolve=False)
            if row["seq"] and not S.q("SELECT 1 FROM record WHERE rowid=?", row["seq"]):       # its place in the order of arrival
                S.db.execute("UPDATE record SET rowid=? WHERE ns=? AND source=? AND key=?", (row["seq"], ns, a, b))
        elif s["what"] == "relation":
            if was is None:
                S.db.execute("DELETE FROM relation WHERE ns=? AND source=? AND rkey=?", (ns, a, b))
            else:
                ends = S.q("SELECT a, b FROM relation WHERE ns=? AND source=? AND rkey=?", ns, a, b)
                ends = ends or [{"a": s["ends"][0], "b": s["ends"][1]}]
                self._write_relation(ns, (a, b, was["type"], ends[0]["a"], ends[0]["b"], was["attributes"], was["valid_from"],
                                          was["valid_to"], None), was["by"])
        else:
            self._write_correction(ns, a, b, was, s.get("ends"))
        self._moved(ns)

    def _moved(self, ns: str) -> None:
        self.S._refs.pop(ns, None)
        self.S._hier.pop(ns, None)

    @staticmethod
    def _about(s: dict) -> str:
        a, b = s["key"]
        return f"{b} on {a}" if s["what"] == "value" else f"{a}:{b}"

    def _since(self, ns: str, eid: int, s: dict) -> str:
        """which later edit changed the same row"""
        for r in self.S.q("SELECT id, steps FROM edit WHERE ns=? AND id>? AND undone IS NULL ORDER BY id DESC LIMIT 1000", ns, eid):
            if any(x["key"] == s["key"] for x in json.loads(r["steps"] or "[]")):
                return f". Take edit {r['id']} back first"
        return ""

    def _unused(self, ns: str, ref: str) -> None:
        """refuse to take back a thing that relations were added to since: they would point at nothing"""
        n = len(self.S.q("SELECT id FROM relation WHERE ns=? AND source=? AND (a=? OR b=?)", ns, HAND, ref, ref))
        if n:
            raise Invalid(f"{ref} has {n} relation{'s' * (n != 1)} added by hand since. Take those back first, or retire it instead")

    # ------------------------------------------------------------------ values
    def _thing(self, ns: str, ref: Any) -> str:
        hits = self.S.lookup(ns, ref)
        if len(hits) != 1:
            raise NotFound(f"{ref} names {'no entity' if not hits else 'more than one entity'}")
        return hits[0]

    def _label(self, ns: str, eid: str) -> dict:
        r = self.S.q("SELECT kind, name FROM entity WHERE ns=? AND id=?", ns, eid)
        return {"thing": eid, "kind": r[0]["kind"] if r else "", "name": r[0]["name"] if r else ""}

    def _value(self, ns: str, eid: str, field: str) -> Any:
        r = self.S.q("SELECT kind, name, attributes FROM entity WHERE ns=? AND id=?", ns, eid)
        return None if not r else r[0][field] if field in ("name", "kind") else json.loads(r[0]["attributes"] or "{}").get(field)

    def _set(self, ns: str, c: dict, run: Run) -> dict:
        eid, fields = self._thing(ns, c.get("thing")), c.get("fields")
        if not isinstance(fields, dict) or not fields:
            raise Invalid("fields: a mapping of field to value (null gives the sources' value back)")
        out: dict = {**self._label(ns, eid), "fields": {}}
        for k, v in fields.items():
            if not isinstance(k, str) or not k.strip():
                raise Invalid("fields: a field needs a name")
            if k == "kind" and v is not None:
                bad = self.S.ontology(ns).check_record(str(v), [])
                if bad:
                    raise Invalid("; ".join(bad))
            held = self.hand_set(ns, eid).get(k)
            was = self._value(ns, eid, k)
            if (held["value"] if held else None) == v:
                continue
            if v is None:
                for i in self._ids(ns, eid):              # an id merged into this one can have brought it
                    self._step(ns, run, "value", [i, k], partial(self._write_value, ns, i, k, None))
            else:
                row = {"value": _j(v), "by": run.by, "at": run.at}
                self._step(ns, run, "value", [eid, k], partial(self._write_value, ns, eid, k, row))
            out["fields"][k] = {"was": was, "now": v}
            if k == "kind":
                run.unresolved = "set"                        # what can be related to it, and whether it is a part, goes by its kind
        return out

    def _write_value(self, ns: str, eid: str, field: str, row: dict | None) -> None:
        db = self.S.db
        if row is None:
            db.execute("DELETE FROM override WHERE ns=? AND entity=? AND field=?", (ns, eid, field))
        else:
            db.execute("INSERT OR REPLACE INTO override (ns, entity, field, value, by, at) VALUES (?,?,?,?,?,?)",
                       (ns, eid, field, row["value"], row["by"], row["at"]))
        self.S._touch(ns, ents={eid, self.S._merged_to(ns, eid)})     # an undo can come after its thing was merged

    def _ids(self, ns: str, eid: str) -> list[str]:
        """an entity's id and every id merged into it, the one whose values win last"""
        return [*sorted((i for i in self.S._history_for(ns, {eid}) if i != eid), reverse=True), eid]

    def hand_set(self, ns: str, eid: str) -> dict[str, dict]:
        """{field: {value, by, at}} for the values set by hand on an entity, or on one that merged into it"""
        out = {}
        for i in self._ids(ns, eid):
            for r in self.S.q("SELECT field, value, by, at FROM override WHERE ns=? AND entity=?", ns, i):
                out[r["field"]] = {"value": json.loads(r["value"]), "by": r["by"], "at": r["at"]}
        return out

    # ------------------------------------------------------------------ things
    def _add(self, ns: str, c: dict, run: Run) -> dict:
        S, name = self.S, str(c.get("name") or "").strip()
        kind = str(c.get("kind") or "")
        if not name:
            raise Invalid("name: what to call the thing")
        key = str(c.get("key") or "") or self._free_key(ns, name)
        ref = f"{HAND}:{key}"
        if S.q("SELECT 1 FROM record WHERE ns=? AND source=? AND key=?", ns, HAND, key) or self.held(ns, HAND, [key]):
            raise Invalid(f"{ref} is there already")
        like = [dict(r) for r in S.q("SELECT id, kind, name FROM entity WHERE ns=? AND name=? COLLATE NOCASE AND merged_into IS NULL "
                                     "AND retired=0 LIMIT 5", ns, name)]
        if like:
            run.warnings.append(f"there {'is' if len(like) == 1 else 'are'} already {len(like)} called {name}: " + ", ".join(x["id"] for x in like))
        rec = {"key": key, "kind": kind, "name": name, "identifiers": c.get("identifiers"), "attributes": c.get("attributes")}
        self._step(ns, run, "record", [HAND, key], lambda: S.put_records(ns, [rec], source=HAND, resolve=False))
        run.unresolved = "add"
        return {"ref": ref, "kind": kind, "name": name, "like": like}

    def _free_key(self, ns: str, name: str) -> str:
        """a key that says what it is, and that nothing added here has or had"""
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "thing"
        used = {r["key"] for t in ("record", "record_aside", "record_gone") for r in
                self.S.q(f"SELECT key FROM {t} WHERE ns=? AND source=? AND key LIKE ?", ns, HAND, base + "%")}
        n = 1
        while (key := base if n == 1 else f"{base}-{n}") in used:
            n += 1
        return key

    def _retire(self, ns: str, c: dict, run: Run) -> dict:
        S, ref = self.S, c.get("thing")
        if ref and not S.lookup(ns, ref):
            run.retired = run.retired or self.retired_names(ns)
            if gone := run.retired(ref):                  # with what it was a part of, or before
                return {**self._label(ns, gone), "already": True}
        first = self._thing(ns, ref)
        if not S.q("SELECT 1 FROM record WHERE ns=? AND entity=? LIMIT 1", ns, first):
            return {**self._label(ns, first), "already": True}        # a part of what this edit retired just before
        going = self._with_parts(ns, first, run.gone) if c.get("parts", True) else [first]
        out: dict = {**self._label(ns, first), "records": [], "parts": [self._label(ns, e) for e in going[1:]], "relations": []}
        for r in S._touching(ns, going, "both"):
            a, b = r["from_entity"] in going, r["to_entity"] in going
            if a and b:
                continue
            far = "to" if a else "from"
            out["relations"].append({"type": r["type"], "way": "out" if a else "in", "of": r["from_entity"] if a else r["to_entity"],
                                     "thing": r[f"{far}_entity"], "kind": r[f"{far}_kind"], "name": r[f"{far}_name"]})
        run.gone.update(going)
        for eid in going:
            for r in S.q("SELECT rowid, * FROM record WHERE ns=? AND entity=? ORDER BY rowid", ns, eid):
                out["records"].append(f"{r['source']}:{r['key']}")
                self._step(ns, run, "aside", [r["source"], r["key"]], partial(self._set_aside, ns, r, run.id))
                if run.retired:
                    run.retired.add(r["source"], r["key"], eid, json.loads(r["identifiers"]))
        run.unresolved = "retire"
        return out

    def _with_parts(self, ns: str, eid: str, gone: set[str]) -> list[str]:
        """a thing, its parts and theirs, without a part that is also a part of something that stays. A relation that has
        ended doesn't count, and neither does a thing in gone, which this edit retired just before"""
        types, now = self.S.ontology(ns).part_types(), datetime.now(UTC)

        def is_part(r: Any) -> bool:
            kinds = types[r["type"]]
            return (kinds is None or r["from_kind"] in kinds) and not has_ended(r["valid_to"], now)
        found, todo = [eid], [eid]
        while todo and types:
            todo = list(dict.fromkeys(r["from_entity"] for r in self.S._touching(ns, todo, "in", list(types)) if r["from_entity"] not in found and is_part(r)))
            found += todo
        shared = True
        while shared and types:
            stays = {r["from_entity"] for r in self.S._touching(ns, found[1:], "out", list(types))
                     if r["to_entity"] not in found and r["to_entity"] not in gone and is_part(r)}
            shared = bool(stays)
            found = [e for e in found if e == eid or e not in stays]
        return found

    def _set_aside(self, ns: str, r: Any, edit: int) -> None:
        data = {"kind": r["kind"], "name": r["name"], "identifiers": json.loads(r["identifiers"]),
                "attributes": json.loads(r["attributes"]), "observed_at": r["observed_at"]}
        self.S.db.execute("INSERT OR REPLACE INTO record_aside (ns, source, key, entity, edit, data, seq, sent) VALUES (?,?,?,?,?,?,?,?)",
                          (ns, r["source"], r["key"], r["entity"], edit, _j(data), r["rowid"], int(r["source"] != HAND)))
        self.S.delete_record(ns, r["source"], r["key"], resolve=False)

    def any_aside(self, ns: str) -> bool:
        return bool(self.S.q("SELECT 1 FROM record_aside WHERE ns=? LIMIT 1", ns))

    def held(self, ns: str, source: str, keys: Iterable[str]) -> str | None:
        """the key, of these, that a person set aside"""
        return next((k for k in keys if self.S.q("SELECT 1 FROM record_aside WHERE ns=? AND source=? AND key=?", ns, source, k)), None)

    def held_as(self, ns: str, rows: list[tuple], full: bool) -> dict[int, str]:
        """Which of a load's records a person set aside: {position in rows: the key it is set aside under}.

        A key says which record it is, here or set aside, unless the load gives that key to another one: then the record it
        was is the one whose keys before (previous_keys) name it. Every record is matched against what was here before the
        load, so the order of the rows doesn't matter. full: a record that isn't among them is gone"""
        S = self.S
        out: dict[int, str] = {}
        named = {(r[0], k) for r in rows for k in (r[1], *r[7])}
        if len(named) < 100:            # an undo puts records back one by one: don't read all that is set aside for each
            aside = {ref for ref in named if self.held(ns, ref[0], [ref[1]]) is not None}
        else:
            aside = {(r["source"], r["key"]) for r in S.q("SELECT source, key FROM record_aside WHERE ns=?", ns)} & named
        about = [i for i, r in enumerate(rows) if (r[0], r[1]) in aside or any((r[0], p) in aside for p in r[7])] if aside else []
        if not about:
            return out
        at = {(r[0], r[1]): i for i, r in enumerate(rows)}
        claims: dict[tuple[str, str], list[int]] = {}
        for i, r in enumerate(rows):
            for p in r[7]:
                if p != r[1]:
                    claims.setdefault((r[0], p), []).append(i)
        here: dict[tuple[str, str], bool] = {}

        def there(ref: tuple[str, str]) -> bool:
            """a record had this key before the load"""
            if ref not in here:
                here[ref] = ref in aside or bool(S.q("SELECT 1 FROM record WHERE ns=? AND source=? AND key=?", ns, *ref))
            return here[ref]

        def before(i: int, *but: tuple[str, str]) -> list[tuple[str, str]]:
            """the keys a row had that name a record, other than its own"""
            return [(rows[i][0], p) for p in rows[i][7] if p != rows[i][1] and (rows[i][0], p) not in but and there((rows[i][0], p))]

        def left(ref: tuple[str, str]) -> bool:
            """the record that had this key has another one in this load"""
            if ref not in at:
                return True
            return any(not there((rows[i][0], rows[i][1])) and (before(at[ref]) or not [x for x in before(i, ref) if x not in at])
                       for i in claims.get(ref, ()))

        for i in about:
            ref = (rows[i][0], rows[i][1])
            if there(ref) and not left(ref):
                if ref in aside:
                    out[i] = ref[1]
                continue
            was = [x for x in before(i) if left(x)]
            held = [x for x in was if x in aside]
            if held and not (full and len(held) < len(was)):       # two in one now: it is the one that is here
                out[i] = held[-1][1]
        for i, r in enumerate(rows) if out else ():           # renamed again in the same load: it is that one still
            if i not in out and not there((r[0], r[1])):
                for p in r[7]:
                    if at.get((r[0], p)) in out and not there((r[0], p)):
                        out[i] = out[at[r[0], p]]
                        break
        return out

    def hold_back(self, ns: str, rows: list[tuple], full: str | None) -> tuple[list[tuple], Callable[[], None]]:
        """From a source's records -> the ones to take, and what to do once they are written. One whose thing a person retired
        stays set aside, with what its source says now. full: these are all that source has, so what isn't among them it no
        longer sends"""
        db, S = self.S.db, self.S
        if not self.any_aside(ns):
            return rows, lambda: None
        held = self.held_as(ns, rows, bool(full))
        if full:
            db.execute("UPDATE record_aside SET sent=0 WHERE ns=? AND source=?", (ns, full))
        take: list[tuple] = []
        asides: dict[tuple[str, str], dict] = {}          # by the key each had
        for i, row in enumerate(rows):
            src, key, kind, name, ids, attrs, obs, prev = row
            was = held.get(i)
            if was is None:
                take.append(row)
                continue
            if (src, was) not in asides:
                r = S.q("SELECT * FROM record_aside WHERE ns=? AND source=? AND key=?", ns, src, was)[0]
                asides[src, was] = {**dict(r), "names": []}
            r = asides[src, was]
            data = {"kind": kind, "name": name, "identifiers": ids, "attributes": attrs, "observed_at": obs}
            old = json.loads(r["data"])
            if {**json.loads(_j(data)), "observed_at": ""} == {**old, "observed_at": ""}:       # as it was: seen when it was
                data = old
            data["observed_at"] = data["observed_at"] or _now_iso()
            if r["key"] != key:
                r["names"] += [r["key"], *prev]
            r.update(key=key, data=_j(data), sent=1)
        db.executemany("DELETE FROM record_aside WHERE ns=? AND source=? AND key=?", [(ns, *ref) for ref in asides])
        db.executemany("INSERT INTO record_aside (ns, source, key, entity, edit, data, seq, sent) VALUES (?,?,?,?,?,?,?,?)",
                       [tuple(r[k] for k in ("ns", "source", "key", "entity", "edit", "data", "seq", "sent")) for r in asides.values()])
        moves = [(src, was, r["key"], list(dict.fromkeys(r["names"]))) for (src, was), r in asides.items() if was != r["key"]]
        self._renamed(ns, "aside", {(src, was): key for src, was, key, _ in moves})

        def follow(todo: list[tuple]) -> None:
            """the ids, the decisions and the names of what moved: a key is left before another record gets it"""
            while todo:
                leaving = {(m[0], m[1]) for m in todo}
                m = next((m for m in todo if (m[0], m[2]) not in leaving), todo[0])
                todo.remove(m)
                src, was, key, prev = m
                db.execute("DELETE FROM record_gone WHERE ns=? AND source=? AND key=?", (ns, src, key))
                db.execute("UPDATE record_gone SET key=? WHERE ns=? AND source=? AND key=?", (key, ns, src, was))
                db.execute("DELETE FROM record_alias WHERE ns=? AND source=? AND old_key=?", (ns, src, key))
                S._follow_rename(ns, src, key, prev)

        later = [m for m in moves if S.q("SELECT 1 FROM record WHERE ns=? AND source=? AND key=?", ns, m[0], m[2])]
        follow([m for m in moves if m not in later])
        return take, lambda: follow(later)                # these have the key of a record that is here, which goes first

    def _renamed(self, ns: str, what: str, moved: dict[tuple[str, str], str]) -> None:
        """sources gave records that are set aside, or relations that were corrected, another key: the edits' undos follow them.
        moved: {(source, key): the new key}"""
        S = self.S
        for x in S.q("SELECT id, steps FROM edit WHERE ns=? AND undone IS NULL AND instr(steps, ?) > 0", ns, f'"what":"{what}"') if moved else ():
            was = json.loads(x["steps"])
            steps = [{**s, "key": [s["key"][0], moved.get(tuple(s["key"]), s["key"][1])]} if s["what"] == what else s for s in was]
            if steps != was:
                S.db.execute("UPDATE edit SET steps=? WHERE id=?", (_j(steps), x["id"]))

    def dropped(self, ns: str, source: str, key: str) -> bool:
        """note that a source took back a record that is set aside -> whether there is one"""
        return bool(self.S.db.execute("UPDATE record_aside SET sent=0 WHERE ns=? AND source=? AND key=?", (ns, source, key)).rowcount)

    def retired(self, ns: str) -> list[dict]:
        """the things people retired, newest first: what each was, who retired it and why, and which of its records a source
        still sends"""
        S, out = self.S, {}
        lost: dict[int, dict[str, list[dict]]] = {}            # the relations each edit took, by thing
        for r in S.q("SELECT a.*, e.at, e.by, e.why, n.kind, n.name, n.attributes FROM record_aside a "
                     "LEFT JOIN edit e ON e.id=a.edit LEFT JOIN entity n ON n.ns=a.ns AND n.id=a.entity WHERE a.ns=? "
                     "ORDER BY a.edit DESC, a.rowid", ns):
            if r["edit"] not in lost:                          # what an edit did can be long: read once, not for each record
                lost[r["edit"]] = {}
                for e in S.q("SELECT changes FROM edit WHERE id=?", r["edit"]):
                    for x in (x for c in json.loads(e["changes"] or "[]") for x in c.get("relations") or ()):
                        lost[r["edit"]].setdefault(x.get("of"), []).append(x)
            if r["entity"] not in out:
                out[r["entity"]] = {"id": r["entity"], "kind": r["kind"] or "", "name": r["name"] or "", "at": r["at"], "by": r["by"] or "",
                                    "why": r["why"] or "", "edit": r["edit"], "attributes": json.loads(r["attributes"] or "{}"),
                                    "relations": lost[r["edit"]].get(r["entity"], []), "records": [], "still_sent": []}
            ref = f"{r['source']}:{r['key']}"
            out[r["entity"]]["records"].append(ref)
            if r["sent"]:
                out[r["entity"]]["still_sent"].append(ref)
        return list(out.values())

    def why_gone(self, ns: str, eid: str) -> str:
        r = self.S.q("SELECT e.id, e.at, e.by, e.why FROM record_aside a JOIN edit e ON e.id=a.edit WHERE a.ns=? AND a.entity=? LIMIT 1", ns, eid)
        if not r:
            return ""
        day = time.strftime("%Y-%m-%d", time.localtime(r[0]["at"]))
        return f"{' by ' + r[0]['by'] if r[0]['by'] else ''} on {day} (edit {r[0]['id']})" + (f": {r[0]['why']}" if r[0]["why"] else "")

    def unexplained(self, ns: str) -> Callable[[Any], str | None]:
        """a function from a relation with an end that names nothing -> that end, unless it names a thing a person retired"""
        gone = self.retired_names(ns)

        def one(r: Any) -> str | None:
            return next((str(end) for end, eid in ((r["a"], r["from_entity"]), (r["b"], r["to_entity"])) if not eid and not gone(end)), None)
        return one

    def retired_names(self, ns: str) -> RetiredNames:
        """what names the things people retired. Reads what is set aside once"""
        names = RetiredNames(self.S, ns)
        for r in self.S.q("SELECT source, key, entity, data FROM record_aside WHERE ns=?", ns):
            names.add(r["source"], r["key"], r["entity"], json.loads(r["data"])["identifiers"])
        return names

    # ------------------------------------------------------------------ relations
    def _relate(self, ns: str, c: dict, run: Run) -> dict:
        S = self.S
        ends = [self._thing(ns, c.get("from")), self._thing(ns, c.get("to"))]
        if ends[0] == ends[1]:
            raise Invalid("a relation needs two different things")
        (row,) = S._parse_relations(ns, [{"type": c.get("type"), "from": S._record_ref_for(ns, c.get("from")),
                                          "to": S._record_ref_for(ns, c.get("to")), "attributes": c.get("attributes"),
                                          "valid_from": _date("valid_from", c.get("valid_from")),
                                          "valid_to": _date("valid_to", c.get("valid_to"))}], HAND)
        rtype, a, b = self._allowed(ns, row[2], *ends), row[3], row[4]
        out = {"type": rtype, "from": self._label(ns, ends[0]), "to": self._label(ns, ends[1])}
        for r in S.q("SELECT id, valid_to FROM relation WHERE ns=? AND type=? AND from_entity=? AND to_entity=?", ns, rtype, *ends):
            if not r["valid_to"]:
                return {**out, "relation": r["id"], "already": True}
        base = key = f"{rtype}|{a}|{b}" + (f"|{row[6]}" if row[6] else "")
        n = 1
        while S.q("SELECT 1 FROM relation WHERE ns=? AND source=? AND rkey=?", ns, HAND, key):
            n += 1
            key = f"{base}#{n}"
        self._step(ns, run, "relation", [HAND, key], lambda: self._write_relation(ns, (HAND, key, *row[2:]), run.by))
        out["key"] = key
        run.related[rtype, ends[0], ends[1]] = None
        return out

    def _allowed(self, ns: str, rtype: str, a: str, b: str) -> str:
        onto, ka, kb = self.S.ontology(ns), self._label(ns, a), self._label(ns, b)
        if not onto.allows(rtype, ka["kind"], kb["kind"]):
            spec = onto.relations[rtype]
            says = " to ".join(", ".join(spec.get(end) or ["anything"]) for end in ("from", "to"))
            raise Invalid(f"{rtype} goes from {says}, not from {ka['kind'] or 'no kind'} ({ka['name']}) to {kb['kind'] or 'no kind'} ({kb['name']})")
        return rtype

    def _crowded(self, ns: str, run: Run) -> None:
        """warn when a thing the edit related has two places in a hierarchy that allows one, once all of the edit is made:
        a move ends the old place too"""
        for spec in self.S.ontology(ns).hierarchies.values():
            if not spec["single_parent"]:
                continue
            up = spec["direction"] == "up"
            side = "to" if up else "from"
            for child in dict.fromkeys(a if up else b for rtype, a, b in run.related if rtype in spec["relations"]):
                over = {r[f"{side}_entity"]: r[f"{side}_name"] for r in
                        self.S._touching(ns, [child], "out" if up else "in", spec["relations"]) if not r["valid_to"]}
                if len(over) > 1:
                    run.warnings.append(f"{self._label(ns, child)['name']} now has {len(over)} places in {spec['label']}: "
                                        f"{', '.join(sorted(over.values()))}")

    def _relation(self, ns: str, ref: Any) -> Any:
        """a relation by its id or {source, key} -> its row"""
        S = self.S
        if isinstance(ref, dict):
            r = S.q("SELECT * FROM relation WHERE ns=? AND source=? AND rkey=?", ns, ref.get("source"), ref.get("key"))
        elif isinstance(ref, int) and not isinstance(ref, bool) or isinstance(ref, str) and ref.isdecimal():
            r = S.q("SELECT * FROM relation WHERE ns=? AND id=?", ns, int(ref))
        else:
            raise Invalid("relation: its id, or {source, key}")
        if not r:
            raise NotFound(f"no relation {ref}")
        return r[0]

    def _ends(self, ns: str, r: Any) -> dict:
        return {"type": r["type"], "source": r["source"], "key": r["rkey"],
                "from": self._label(ns, r["from_entity"] or r["a"]), "to": self._label(ns, r["to_entity"] or r["b"])}

    def _correct(self, ns: str, c: dict, run: Run) -> dict:
        r = self._relation(ns, c.get("relation"))
        attrs = c.get("attributes") or {}
        if not isinstance(attrs, dict):
            raise Invalid("attributes: a mapping (null gives the source's value back)")
        dates = {k: _date(k, c[k]) for k in ("valid_from", "valid_to") if k in c}
        if not attrs and not dates:
            raise Invalid("nothing to correct: give attributes, valid_from or valid_to")
        out = {**self._ends(ns, r), "relation": r["id"]}
        old = {**json.loads(r["attributes"] or "{}"), "valid_from": r["valid_from"], "valid_to": r["valid_to"]}
        src, key = r["source"], r["rkey"]
        if src == HAND:
            new = {**json.loads(r["attributes"] or "{}"), **attrs}
            row = (src, key, r["type"], r["a"], r["b"], _j({k: v for k, v in new.items() if v is not None}),
                   dates.get("valid_from", r["valid_from"]), dates.get("valid_to", r["valid_to"]), r["confidence"])
            self._step(ns, run, "relation", [src, key], lambda: self._write_relation(ns, row, r["by"]))
        else:
            fix = self.corrections(ns, src, key).get((src, key))
            fields = json.loads(fix["fields"]) if fix else {}
            fields["attributes"] = {k: v for k, v in {**(fields.get("attributes") or {}), **attrs}.items() if v is not None}
            for k, v in dates.items():
                fields[k] = v
            self._step(ns, run, "correction", [src, key], lambda: self._write_correction(
                ns, src, key, {"taken_away": 0, "fields": _j(fields), "by": run.by, "at": run.at}))
        now = self._relation(ns, {"source": src, "key": key})
        new = {**json.loads(now["attributes"] or "{}"), "valid_from": now["valid_from"], "valid_to": now["valid_to"]}
        out["fields"] = {k: {"was": old.get(k), "now": new.get(k)} for k in sorted({*old, *new}) if old.get(k) != new.get(k)}
        return out

    def _unrelate(self, ns: str, c: dict, run: Run) -> dict:
        r = self._relation(ns, c.get("relation"))
        src, key = r["source"], r["rkey"]
        if src == HAND:
            self._step(ns, run, "relation", [src, key], lambda: self.S.db.execute("DELETE FROM relation WHERE id=?", (r["id"],)))
            run.steps[-1]["ends"] = [r["a"], r["b"]]
        else:
            fix = self.corrections(ns, src, key).get((src, key))
            self._step(ns, run, "correction", [src, key], lambda: self._write_correction(
                ns, src, key, {"taken_away": 1, "fields": fix["fields"] if fix else "{}", "by": run.by, "at": run.at}))
        self._moved(ns)
        return self._ends(ns, r)

    def _restore(self, ns: str, c: dict, run: Run) -> dict:
        ref = c.get("relation")
        if not isinstance(ref, dict):
            r = self._relation(ns, ref)
            ref = {"source": r["source"], "key": r["rkey"]}
        src, key = str(ref.get("source")), str(ref.get("key"))
        fix = self.corrections(ns, src, key).get((src, key))
        if not fix:
            raise NotFound(f"nothing was corrected on the relation {src}:{key}")
        self._step(ns, run, "correction", [src, key], lambda: self._write_correction(ns, src, key, None))
        run.steps[-1]["ends"] = fix["ends"]
        return self._ends(ns, self._relation(ns, ref)) if fix["said"] else {"source": src, "key": key}

    def _write_relation(self, ns: str, row: tuple, by: str) -> None:
        S = self.S
        S._write_relation(ns, row, time.time(), by)
        S._link_rows(ns, [S.q("SELECT id FROM relation WHERE ns=? AND source=? AND rkey=?", ns, row[0], row[1])[0]["id"]])
        self._moved(ns)

    def repoint(self, ns: str) -> None:
        """After a resolve: a relation people added names one record of each thing. When that record is gone and the thing is
        still there, by its other records, name one of those"""
        S = self.S
        for r in S.q("SELECT id, a, b, from_entity, to_entity FROM relation WHERE ns=? AND source=? AND (from_entity IS NULL OR "
                     "to_entity IS NULL)", ns, HAND):
            for end, ref, eid in (("a", r["a"], r["from_entity"]), ("b", r["b"], r["to_entity"])):
                src, colon, key = ref.partition(":")      # an identifier or an id says by itself what it names
                was = S.q("SELECT entity FROM record_gone WHERE ns=? AND source=? AND key=?", ns, src, key) if colon and not eid else []
                live = S.follow(ns, was[0]["entity"]) if was else None
                if live:
                    S.db.execute(f"UPDATE relation SET {end}=? WHERE id=?", (S._record_ref_for(ns, live), r["id"]))
                    S._link_rows(ns, [r["id"]])

    # ------------------------------------------------------------------ corrections: what a person says over a source's relation
    def corrections(self, ns: str, source: str | None = None, key: str | None = None) -> dict[tuple[str, str], dict]:
        """{(source, key): {taken_away, fields, said, ends, by, at}}: every one, or one relation's. said is the source's row, or
        None while it doesn't send it; ends its type and the two things, as the source named them last"""
        one = " AND source=? AND rkey=?" if source is not None else ""
        return {(r["source"], r["rkey"]): {**dict(r), "said": json.loads(r["said"]) if r["said"] else None,
                                             "ends": json.loads(r["ends"] or "null")}
                for r in self.S.q(f"SELECT * FROM correction WHERE ns=?{one}", ns, *((source, key) if one else ()))}

    def said(self, ns: str, source: str, key: str, row: tuple | None) -> None:
        """a source sent another version of a relation a person corrected, or None: it doesn't send it any more"""
        self.S.db.execute("UPDATE correction SET said=?, ends=coalesce(?, ends) WHERE ns=? AND source=? AND rkey=?",
                          (json.dumps(row) if row else None, _j(row[:3]) if row else None, ns, source, key))
        self._apply(ns, source, key)

    def follow_renames(self, ns: str) -> None:
        """A relation without a key of its own is known by its type and ends, so it has another key once a source renames the
        record at one of them. What a person said of it holds for the one its source sends now"""
        S, fixes = self.S, self.corrections(ns)
        moved: dict[tuple[str, str], str] = {}
        if not fixes:
            return
        current = S._current(ns)
        for (src, old), fix in fixes.items():
            if not fix["ends"] or old != "|".join(fix["ends"]):
                continue
            rtype, a, b = fix["ends"]
            for new in dict.fromkeys(f"{rtype}|{x}|{y}" for x in (current(a), a) for y in (current(b), b)):
                r = S.q(f"SELECT {', '.join(RELATION_COLUMNS)} FROM relation WHERE ns=? AND source=? AND rkey=?", ns, src, new)
                if new != old and r and (src, new) not in fixes:
                    S.db.execute("DELETE FROM relation WHERE ns=? AND source=? AND rkey=?", (ns, src, old))
                    S.db.execute("UPDATE correction SET rkey=? WHERE ns=? AND source=? AND rkey=?", (new, ns, src, old))
                    moved[src, old] = new
                    self.said(ns, src, new, tuple(r[0]))
                    break
        self._renamed(ns, "correction", moved)

    def _write_correction(self, ns: str, source: str, key: str, row: dict | None, named: list | None = None) -> None:
        """store, change or drop a correction, and make the relation what it says. named: its ends, for one that may not be sent"""
        S = self.S
        fix = self.corrections(ns, source, key).get((source, key))
        if fix:
            said = fix["said"]
        else:
            r = S.q(f"SELECT {', '.join(RELATION_COLUMNS)} FROM relation WHERE ns=? AND source=? AND rkey=?", ns, source, key)
            said = list(r[0]) if r else None
        ends = said[:3] if said else fix["ends"] if fix else named
        S.db.execute("INSERT OR REPLACE INTO correction (ns, source, rkey, taken_away, fields, said, ends, by, at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (ns, source, key, *((row["taken_away"], row["fields"]) if row else (0, "{}")), json.dumps(said) if said else None, _j(ends),
                      *((row["by"], row["at"]) if row else ("", 0))))
        self._apply(ns, source, key)
        if row is None:
            S.db.execute("DELETE FROM correction WHERE ns=? AND source=? AND rkey=?", (ns, source, key))

    def _apply(self, ns: str, source: str, key: str) -> None:
        """a corrected relation's row: what its source says, with the correction over it; none when it is taken away or no
        longer sent"""
        S, fix = self.S, self.corrections(ns, source, key)[(source, key)]
        if fix["taken_away"] or not fix["said"]:
            S.db.execute("DELETE FROM relation WHERE ns=? AND source=? AND rkey=?", (ns, source, key))
        else:
            fields = json.loads(fix["fields"] or "{}")
            row = dict(zip(RELATION_COLUMNS, fix["said"], strict=True))
            row["attributes"] = _j({**json.loads(row["attributes"] or "{}"), **(fields.get("attributes") or {})})
            row.update({k: fields[k] for k in ("valid_from", "valid_to") if k in fields})
            S._write_relation(ns, (source, key, *row.values()), time.time())
            S._link_rows(ns, [S.q("SELECT id FROM relation WHERE ns=? AND source=? AND rkey=?", ns, source, key)[0]["id"]])
        self._moved(ns)

    def mark(self, ns: str, rels: list[dict]) -> list[dict]:
        """say on each corrected relation who corrected it, when, and what its source says"""
        fixes = self.corrections(ns) if rels else {}
        for r in rels if fixes else ():
            fix = fixes.get((r["source"], r["key"]))
            if fix and fix["said"]:
                said = dict(zip(RELATION_COLUMNS, fix["said"], strict=True))
                r["corrected"] = {"by": fix["by"], "at": fix["at"], "said": {
                    "attributes": json.loads(said["attributes"] or "{}"), "valid_from": said["valid_from"], "valid_to": said["valid_to"]}}
        return rels

    def taken_away(self, ns: str, eid: str) -> list[dict]:
        """the relations of an entity that a source says and a person took away"""
        out = []
        for (src, key), fix in self.corrections(ns).items():
            if not fix["taken_away"] or not fix["said"]:
                continue
            said = dict(zip(RELATION_COLUMNS, fix["said"], strict=True))
            a, b = self.S._end(ns, said["a"]), self.S._end(ns, said["b"])
            if eid in (a, b):
                out.append({"source": src, "key": key, "type": said["type"], "by": fix["by"], "at": fix["at"],
                            "from": self._label(ns, a or said["a"]), "to": self._label(ns, b or said["b"])})
        return out

    # ------------------------------------------------------------------ what an edit did, said once it is resolved
    def _finish(self, ns: str, done: list[dict], run: Run) -> None:
        for d in done:
            if d["do"] == "set":
                live = self.S.follow(ns, d["thing"]) or d["thing"]
                for k, f in d["fields"].items():
                    f["now"] = self._value(ns, live, k)
            elif d["do"] == "add":
                d["thing"] = self.S.resolve_one(ns, d["ref"])
                d["joined"] = len(self.S.q("SELECT 1 FROM record WHERE ns=? AND entity=? LIMIT 2", ns, d["thing"])) > 1
            elif d["do"] == "relate" and d.get("key"):
                r = self.S.q("SELECT id FROM relation WHERE ns=? AND source=? AND rkey=?", ns, HAND, d["key"])
                d["relation"] = r[0]["id"] if r else None

    # ------------------------------------------------------------------ what forms offer, and copies
    def fields(self, ns: str, kind: str | None = None, rtype: str | None = None, most: int = 12) -> list[dict]:
        """the attributes in use on entities of a kind, or on relations of a type, most used first, each with its most common
        values: [{field, used, values}]"""
        table, col, want = ("relation", "type", rtype) if rtype is not None else ("entity", "kind", kind)
        live = " AND merged_into IS NULL AND retired=0" if table == "entity" else ""
        rows = self.S.q(f"SELECT attributes FROM {table} WHERE ns=?{live}" + (f" AND {col}=?" if want is not None else "") + " LIMIT 5000",
                        ns, *((want,) if want is not None else ()))
        seen: dict[str, dict[str, int]] = {}
        for r in rows:
            for k, v in json.loads(r["attributes"] or "{}").items():
                n = seen.setdefault(k, {})
                n[_j(v)] = n.get(_j(v), 0) + 1
        return [{"field": k, "used": sum(vs.values()), "values": [json.loads(v) for v, _ in sorted(vs.items(), key=lambda x: (-x[1], x[0]))[:most]]}
                for k, vs in sorted(seen.items(), key=lambda x: (-sum(x[1].values()), x[0]))]

    def export(self, ns: str) -> dict:
        q = self.S.q
        return {"edits": [{k: json.loads(r[k] or "[]") if k in ("changes", "steps") else r[k] for k in
                           ("id", "at", "by", "why", "changes", "steps", "undone", "undone_by")} for r in q("SELECT * FROM edit WHERE ns=? ORDER BY id", ns)],
                "set_aside": [{**{k: r[k] for k in ("source", "key", "entity", "edit", "sent")}, **json.loads(r["data"])}
                              for r in q("SELECT * FROM record_aside WHERE ns=?", ns)],
                "retired": [{"id": r["id"], "kind": r["kind"], "name": r["name"], "attributes": json.loads(r["attributes"] or "{}")} for r in
                            q("SELECT * FROM entity WHERE ns=? AND id IN (SELECT entity FROM record_aside WHERE ns=?)", ns, ns)],
                "corrections": [{"source": src, "key": key, "ends": f["ends"], "taken_away": bool(f["taken_away"]), "fields": json.loads(f["fields"]),
                                 "said": f["said"], "by": f["by"], "at": f["at"]} for (src, key), f in self.corrections(ns).items()]}

    def import_(self, ns: str, doc: dict) -> None:
        """what export wrote, into a namespace that has its records and relations; its edits get new ids"""
        db, ids = self.S.db, {}
        for e in doc.get("edits") or []:
            cur = db.execute("INSERT INTO edit (ns, at, by, why, undone, undone_by) VALUES (?,?,?,?,?,?)",
                             (ns, e["at"], e.get("by") or "", e.get("why") or "", e.get("undone"), e.get("undone_by")))
            ids[e["id"]] = cur.lastrowid
        for e in doc.get("edits") or []:
            steps = [{**s, "was": ids.get(s["was"]), "now": ids.get(s["now"])} if s["what"] == "aside" else s for s in e.get("steps") or []]
            db.execute("UPDATE edit SET changes=?, steps=? WHERE id=?", (_j(e.get("changes") or []), _j(steps), ids[e["id"]]))
        for r in doc.get("set_aside") or []:
            db.execute("INSERT OR REPLACE INTO record_aside (ns, source, key, entity, edit, data, sent) VALUES (?,?,?,?,?,?,?)",
                       (ns, r["source"], r["key"], r["entity"], ids.get(r["edit"]), _j({k: r[k] for k in RECORD_COLUMNS}), int(r["sent"])))
        for e in doc.get("retired") or []:                # what each was called: the resolve has no records to say it
            db.execute("UPDATE entity SET kind=?, name=?, attributes=? WHERE ns=? AND id=?", (e["kind"], e["name"], _j(e["attributes"]), ns, e["id"]))
        for c in doc.get("corrections") or []:
            db.execute("INSERT OR REPLACE INTO correction (ns, source, rkey, taken_away, fields, said, ends, by, at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (ns, c["source"], c["key"], int(c["taken_away"]), _j(c["fields"]), json.dumps(c["said"]) if c["said"] else None, _j(c["ends"]), c["by"], c["at"]))
            self._apply(ns, c["source"], c["key"])


class RetiredNames:
    """a reference -> the thing a person retired that it names, if any"""

    def __init__(self, store: Store, ns: str):
        self.S, self.ns = store, ns
        self.names: dict[str, str] = {}

    def add(self, source: str, key: str, eid: str, identifiers: list) -> None:
        onto = self.S.ontology(self.ns)
        self.names[eid] = self.names[f"{source}:{key}"] = eid
        self.names.update({f"{s}={onto.normalize(s, v)}": eid for s, v in identifiers})

    def __call__(self, ref: Any) -> str | None:
        S, ns, names, ref = self.S, self.ns, self.names, str(ref)
        if not names or ref in names:
            return names.get(ref)
        src, colon, key = ref.partition(":")
        if colon and (hit := names.get(f"{src}:{S._canon_key(ns, src, key)}")):
            return hit
        return names.get(S._ref_key(S.ontology(ns), ref) or "") or names.get(S._merged_to(ns, ref) or "")


class Run:
    """an edit while it is being made"""

    def __init__(self, by: str, why: str, at: float):
        self.by, self.why, self.at = by, why, at
        self.id = 0
        self.steps: list[dict] = []
        self.warnings: list[str] = []
        self.related: dict[tuple[str, str, str], None] = {}       # the relations it added, by type and ends
        self.gone: set[str] = set()                   # the things it retired
        self.retired: RetiredNames | None = None      # what is retired, once a change asked
        self.unresolved = ""                  # what was done since the last resolve that needs one: add or retire
