"""Lattice's storage and operations: namespaces, records, relations, decisions and overrides in SQLite, and the
resolved entities they produce.

Every write that can change who is who (records, decisions, overrides, the ontology) re-resolves its namespace
before it returns, unless the caller asks to defer it (``resolve=False``) and calls :meth:`Store.resolve` later.
Relations don't re-resolve: they point at records, entities or identifiers and are mapped to entities when read.

References, wherever one names a thing:
  lt-3f9a0c2b1d          an entity id (an id that was merged follows to the one that won)
  <source>:<key>         a record: the source that sent it and its key there ("crm:C-100", "sap:OSB-20-P-1001A")
  <scheme>=<value>       an identifier, when exactly one entity has it ("email=ana@example.com", "serial=SN40123")
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timezone

from . import engine
from .engine import Record
from .ontology import Ontology

NS = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
SOURCE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
ENTITY_ID = re.compile(r"^lt-[0-9a-z]{6,32}$")
RECORD_REF = re.compile(r"^([a-z][a-z0-9_.-]{0,63}):(.+)$", re.S)
IDENT_REF = re.compile(r"^([A-Za-z][\w.-]{0,63})=(.+)$", re.S)

SCHEMA = """
CREATE TABLE IF NOT EXISTS namespace (name TEXT PRIMARY KEY, ontology TEXT NOT NULL DEFAULT '{}', created REAL);
CREATE TABLE IF NOT EXISTS record (
  ns TEXT, source TEXT, key TEXT, kind TEXT, name TEXT, identifiers TEXT, attributes TEXT, observed_at TEXT,
  updated REAL, entity TEXT, PRIMARY KEY (ns, source, key));
CREATE TABLE IF NOT EXISTS record_alias (ns TEXT, source TEXT, old_key TEXT, key TEXT, PRIMARY KEY (ns, source, old_key));
CREATE TABLE IF NOT EXISTS relation (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ns TEXT, source TEXT, rkey TEXT, type TEXT, a TEXT, b TEXT, attributes TEXT,
  valid_from TEXT, valid_to TEXT, confidence REAL, updated REAL, UNIQUE (ns, source, rkey));
CREATE TABLE IF NOT EXISTS decision (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ns TEXT, a TEXT, b TEXT, same INTEGER, by TEXT, why TEXT, at REAL);
CREATE TABLE IF NOT EXISTS override (ns TEXT, entity TEXT, field TEXT, value TEXT, by TEXT, at REAL,
  PRIMARY KEY (ns, entity, field));
CREATE TABLE IF NOT EXISTS entity (
  ns TEXT, id TEXT, kind TEXT, name TEXT, attributes TEXT, conflicts TEXT, sources TEXT, members INTEGER,
  merged_into TEXT, retired INTEGER DEFAULT 0, created REAL, updated REAL, PRIMARY KEY (ns, id));
CREATE TABLE IF NOT EXISTS event (seq INTEGER PRIMARY KEY AUTOINCREMENT, ns TEXT, at REAL, type TEXT, id TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS issue (ns TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS source_sync (ns TEXT, source TEXT, what TEXT, at REAL, counts TEXT, PRIMARY KEY (ns, source, what));
CREATE INDEX IF NOT EXISTS record_entity ON record (ns, entity);
CREATE INDEX IF NOT EXISTS relation_type ON relation (ns, type);
CREATE INDEX IF NOT EXISTS event_ns ON event (ns, seq);
"""


class NotFound(LookupError):
    pass


class Invalid(ValueError):
    pass


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _j(v):
    return json.dumps(v, separators=(",", ":"), sort_keys=True, default=str)


def _identifiers(v) -> list[list[str]]:
    """{"email": "a@x.com", "phone": ["555 0100", "555 0101"]} or [["email", "a@x.com"], ...] or [{"scheme", "value"}] -> pairs"""
    out = []
    if isinstance(v, dict):
        for s, vals in v.items():
            for x in vals if isinstance(vals, list) else [vals]:
                if x not in (None, ""):
                    out.append([str(s), str(x)])
    elif isinstance(v, list):
        for x in v:
            if isinstance(x, dict) and "scheme" in x and "value" in x:
                out.append([str(x["scheme"]), str(x["value"])])
            elif isinstance(x, (list, tuple)) and len(x) == 2:
                out.append([str(x[0]), str(x[1])])
            else:
                raise Invalid(f"identifier {x!r}: each is [scheme, value] or {{scheme, value}}")
    elif v is not None:
        raise Invalid("identifiers: a mapping of scheme to value(s), or a list of [scheme, value]")
    for s, _ in out:
        if not re.match(r"^[A-Za-z][\w.-]{0,63}$", s):
            raise Invalid(f"identifier scheme {s!r}: letters, digits, _, . or -, starting with a letter")
    return sorted(dict.fromkeys(tuple(p) for p in out))


def ref_string(r) -> str:
    """a reference in any accepted form -> its string form"""
    if isinstance(r, str):
        return r
    if isinstance(r, dict):
        if r.get("entity"):
            return str(r["entity"])
        if r.get("source") and r.get("key") is not None:
            return f"{r['source']}:{r['key']}"
        if r.get("scheme") and r.get("value") is not None:
            return f"{r['scheme']}={r['value']}"
    raise Invalid(f"reference {r!r}: an entity id, 'source:key', 'scheme=value' or one of {{entity}}, {{source, key}}, {{scheme, value}}")


AUTO = "lattice (auto_join)"          # who an automatic join's decision is by


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        self._onto: dict[str, Ontology] = {}
        self._suggest: dict[str, list] = {}
        self._refs: dict[str, dict] = {}          # ns -> {ref: [entity ids]}, until the next write that moves things
        self._idents: dict[str, dict] = {}        # ns -> {(scheme, normalized value): {entity ids}}
        self._gone: dict[str, dict] = {}          # ns -> {entity id: [refs of its records deleted since the last resolve]}

    def _changed(self, ns: str) -> None:
        """forget what was worked out from the records: they, the ontology or the crosswalk changed"""
        self._refs.pop(ns, None)
        self._idents.pop(ns, None)
        self._model: dict[str, dict] = {}         # the fitted probabilistic model, per namespace

    # ------------------------------------------------------------------ helpers
    def q(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def _tx(self):
        store = self

        class Tx:
            def __enter__(self):
                store.lock.acquire()
                store.db.execute("BEGIN IMMEDIATE")

            def __exit__(self, et, ev, tb):
                try:
                    store.db.execute("ROLLBACK" if et else "COMMIT")
                finally:
                    store.lock.release()
        return Tx()

    # ------------------------------------------------------------------ namespaces and ontology
    def namespaces(self) -> list[dict]:
        out = []
        for r in self.q("SELECT name, ontology, created FROM namespace ORDER BY name"):
            n = self.q("SELECT count(*) c FROM entity WHERE ns=? AND merged_into IS NULL AND retired=0", r["name"])[0]["c"]
            o = json.loads(r["ontology"] or "{}")
            out.append({"name": r["name"], "label": o.get("label") or r["name"], "description": o.get("description") or "",
                        "entities": n})
        return out

    def ensure_ns(self, ns: str, create=True) -> None:
        if not NS.match(ns or ""):
            raise Invalid(f"namespace {ns!r}: lowercase letters, digits, _ or -, starting with a letter")
        if self.q("SELECT 1 FROM namespace WHERE name=?", ns):
            return
        if not create:
            raise NotFound(f"no namespace {ns}")
        self.db.execute("INSERT OR IGNORE INTO namespace (name, ontology, created) VALUES (?, '{}', ?)", (ns, time.time()))

    def ontology(self, ns: str) -> Ontology:
        if ns not in self._onto:
            row = self.q("SELECT ontology FROM namespace WHERE name=?", ns)
            self._onto[ns] = Ontology(json.loads(row[0]["ontology"]) if row else {})
        return self._onto[ns]

    def set_ontology(self, ns: str, doc: dict, resolve=True) -> dict:
        o = Ontology(doc)        # raises ValueError with every problem
        with self.lock:
            self.ensure_ns(ns)
            self.db.execute("UPDATE namespace SET ontology=? WHERE name=?", (_j(doc or {}), ns))
            self._onto[ns] = o
            self._changed(ns)
            if resolve:
                self.resolve(ns, cause={"what": "ontology"})
        return o.doc

    def ontology_report(self, ns: str) -> dict:
        """what the namespace uses next to what its ontology declares"""
        o = self.ontology(ns)
        kinds = {r["kind"]: r["c"] for r in self.q("SELECT kind, count(*) c FROM entity WHERE ns=? AND merged_into IS NULL AND retired=0 GROUP BY kind", ns)}
        rtypes = {r["type"]: r["c"] for r in self.q("SELECT type, count(*) c FROM relation WHERE ns=? GROUP BY type", ns)}
        schemes = {}
        for r in self.q("SELECT identifiers FROM record WHERE ns=?", ns):
            for s, _ in json.loads(r["identifiers"]):
                schemes[s] = schemes.get(s, 0) + 1
        bad_links = []
        for rel in self.relations(ns, limit=100000)["relations"]:
            if rel["from_entity"] and rel["to_entity"] and not o.allows(rel["type"], rel["from_kind"], rel["to_kind"]):
                bad_links.append({"id": rel["id"], "type": rel["type"], "from_kind": rel["from_kind"], "to_kind": rel["to_kind"]})
        return {"ontology": o.doc,
                "kinds": {k: {"entities": n, "declared": k in o.kinds} for k, n in sorted(kinds.items())},
                "relations": {k: {"relations": n, "declared": k in o.relations} for k, n in sorted(rtypes.items())},
                "identifiers": {k: {"records": n, "declared": k in o.identifiers, "match": o.scheme(k)["match"]} for k, n in sorted(schemes.items())},
                "undeclared": {"kinds": sorted(k for k in kinds if k and k not in o.kinds),
                               "relations": sorted(k for k in rtypes if k not in o.relations),
                               "identifiers": sorted(k for k in schemes if k not in o.identifiers)},
                "disallowed_relations": bad_links[:500]}

    # ------------------------------------------------------------------ records
    def _onto_or_empty(self, ns: str) -> Ontology:
        return self.ontology(ns) if self.q("SELECT 1 FROM namespace WHERE name=?", ns) else Ontology()

    def _parse_records(self, ns: str, records: list, source: str | None, replace: bool) -> list[tuple]:
        """records as clients send them -> (source, key, kind, name, identifiers, attributes, observed_at,
        previous_keys) rows, or Invalid with every problem"""
        rows, errs = [], []
        onto = self._onto_or_empty(ns)
        for i, r in enumerate(records or []):
            try:
                if not isinstance(r, dict):
                    raise Invalid("a record is a mapping")
                src = str(r.get("source") or source or "")
                if not SOURCE.match(src):
                    raise Invalid(f"source {src!r}: lowercase letters, digits, _, . or -, starting with a letter")
                if source and src != source and replace:
                    raise Invalid(f"source {src} in a replace of {source}")
                key = r.get("key")
                if key in (None, ""):
                    raise Invalid("key: the record's id in its source")
                ids = _identifiers(r.get("identifiers"))
                attrs = r.get("attributes") or {}
                if not isinstance(attrs, dict):
                    raise Invalid("attributes: a mapping")
                kind = str(r.get("kind") or "")
                bad = onto.check_record(kind, [s for s, _ in ids])
                if bad:
                    raise Invalid("; ".join(bad))
                prev = r.get("previous_keys") or []
                if not isinstance(prev, list):
                    raise Invalid("previous_keys: a list")
                rows.append((src, str(key), kind, str(r.get("name") or ""), ids, attrs, str(r.get("observed_at") or ""), [str(p) for p in prev]))
            except Invalid as e:
                errs.append(f"records[{i}]: {e}")
        if errs:
            raise Invalid("; ".join(errs[:50]))
        return rows

    def put_records(self, ns: str, records: list, source: str | None = None, replace=False, resolve=True,
                    cause: dict | None = None) -> dict:
        """Upsert records. replace=True (with source) makes this the full set for that source: its records not in
        the batch are deleted. -> counts and the resolve result."""
        if replace and not source:
            raise Invalid("replace needs a source: it removes that source's records that aren't in the batch")
        rows = self._parse_records(ns, records, source, replace)
        now = time.time()
        with self._tx():
            self.ensure_ns(ns)
            added = updated = unchanged = removed = 0
            for src, key, kind, name, ids, attrs, obs, prev in rows:
                old = self.q("SELECT kind, name, identifiers, attributes, observed_at FROM record WHERE ns=? AND source=? AND key=?", ns, src, key)
                vals = (kind, name, _j(ids), _j(attrs), obs or _now_iso())
                if old and (old[0]["kind"], old[0]["name"], old[0]["identifiers"], old[0]["attributes"]) == vals[:4]:
                    unchanged += 1
                    continue
                if old:
                    updated += 1
                    self.db.execute("UPDATE record SET kind=?, name=?, identifiers=?, attributes=?, observed_at=?, updated=? WHERE ns=? AND source=? AND key=?",
                                    (*vals, now, ns, src, key))
                else:
                    added += 1
                    # a renamed key: carry the old record's entity over, so the id stays
                    carried = None
                    for p in prev:
                        o = self.q("SELECT entity FROM record WHERE ns=? AND source=? AND key=?", ns, src, p)
                        if o:
                            carried = o[0]["entity"]
                            self.db.execute("DELETE FROM record WHERE ns=? AND source=? AND key=?", (ns, src, p))
                    self.db.execute("INSERT INTO record (ns, source, key, kind, name, identifiers, attributes, observed_at, updated, entity) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                    (ns, src, key, *vals, now, carried))
                for p in prev:
                    if p != key:
                        self.db.execute("INSERT OR REPLACE INTO record_alias (ns, source, old_key, key) VALUES (?,?,?,?)", (ns, src, p, key))
            if replace:
                keep = {k for s, k, *_ in rows}
                for r in self.q("SELECT key, entity FROM record WHERE ns=? AND source=?", ns, source):
                    if r["key"] not in keep:
                        self.db.execute("DELETE FROM record WHERE ns=? AND source=? AND key=?", (ns, source, r["key"]))
                        self._gone.setdefault(ns, {}).setdefault(r["entity"], []).append(f"{source}:{r['key']}")
                        removed += 1
        out = {"added": added, "updated": updated, "unchanged": unchanged, "removed": removed}
        self._synced(ns, sorted({r[0] for r in rows} | ({source} if source else set())), "records", out, now)
        if added or updated or removed:
            self._changed(ns)
        if resolve and (added or updated or removed):
            out["resolve"] = self.resolve(ns, cause=cause or {"what": "records", "source": source or ", ".join(sorted({r[0] for r in rows}))})
        return out

    def _synced(self, ns: str, sources: list, what: str, counts: dict, at: float) -> None:
        """remember when each source last sent its records or relations, and what changed"""
        for src in sources:
            self.db.execute("INSERT OR REPLACE INTO source_sync (ns, source, what, at, counts) VALUES (?,?,?,?,?)",
                            (ns, src, what, at, _j(counts if len(sources) == 1 else {})))

    def delete_record(self, ns: str, source: str, key: str, resolve=True) -> dict:
        with self.lock:
            old = self.q("SELECT entity FROM record WHERE ns=? AND source=? AND key=?", ns, source, key)
            n = self.db.execute("DELETE FROM record WHERE ns=? AND source=? AND key=?", (ns, source, key)).rowcount
            if old:
                self._gone.setdefault(ns, {}).setdefault(old[0]["entity"], []).append(f"{source}:{key}")
            if not n:
                raise NotFound(f"no record {source}:{key}")
            self._changed(ns)
            return {"removed": n, **({"resolve": self.resolve(ns, cause={"what": "delete", "record": f"{source}:{key}"})} if resolve else {})}

    def _canon_key(self, ns, source, key):
        a = self.q("SELECT key FROM record_alias WHERE ns=? AND source=? AND old_key=?", ns, source, key)
        return a[0]["key"] if a else key

    def get_record(self, ns: str, source: str, key: str) -> dict:
        key = self._canon_key(ns, source, key)
        r = self.q("SELECT * FROM record WHERE ns=? AND source=? AND key=?", ns, source, key)
        if not r:
            raise NotFound(f"no record {source}:{key}")
        return self._record(r[0])

    def _record(self, r) -> dict:
        return {"source": r["source"], "key": r["key"], "ref": f"{r['source']}:{r['key']}", "kind": r["kind"], "name": r["name"],
                "identifiers": json.loads(r["identifiers"]), "attributes": json.loads(r["attributes"]),
                "observed_at": r["observed_at"], "entity": r["entity"]}

    def records(self, ns: str, source: str | None = None, limit=500, offset=0) -> dict:
        args = [ns] + ([source] if source else [])
        where = "ns=?" + (" AND source=?" if source else "")
        total = self.q(f"SELECT count(*) c FROM record WHERE {where}", *args)[0]["c"]
        rows = self.q(f"SELECT * FROM record WHERE {where} ORDER BY source, key LIMIT ? OFFSET ?", *args, limit, offset)
        return {"total": total, "records": [self._record(r) for r in rows]}

    def sources(self, ns: str) -> list[dict]:
        """each source: its records and relations, when it last sent either (last_sync), what that sync changed,
        and when one of its records last changed (last_update)"""
        out: dict[str, dict] = {}

        def one(src):
            return out.setdefault(src, {"source": src, "records": 0, "relations": 0, "last_update": None, "last_sync": None,
                                        "last_counts": {}})
        for r in self.q("SELECT source, count(*) c, max(updated) u FROM record WHERE ns=? GROUP BY source", ns):
            one(r["source"]).update(records=r["c"], last_update=r["u"])
        for r in self.q("SELECT source, count(*) c FROM relation WHERE ns=? GROUP BY source", ns):
            one(r["source"])["relations"] = r["c"]
        for r in self.q("SELECT source, what, at, counts FROM source_sync WHERE ns=?", ns):
            o = one(r["source"])
            o["last_sync"] = max(o["last_sync"] or 0, r["at"])
            o["last_counts"][r["what"]] = json.loads(r["counts"] or "{}")
        return [out[k] for k in sorted(out)]

    # ------------------------------------------------------------------ sync: several sources' full sets at once
    def _batches(self, batches) -> list[dict]:
        if not isinstance(batches, list) or not batches:
            raise Invalid("sources: a list of {source, records, relations}")
        out, seen = [], set()
        for i, b in enumerate(batches):
            if not isinstance(b, dict) or not SOURCE.match(str(b.get("source") or "")):
                raise Invalid(f"sources[{i}]: a mapping with a source (lowercase letters, digits, _, . or -)")
            if b["source"] in seen:
                raise Invalid(f"sources[{i}]: {b['source']} is listed twice")
            seen.add(b["source"])
            for k in ("records", "relations"):
                if k in b and not isinstance(b[k], list):
                    raise Invalid(f"sources[{i}].{k}: a list")
            out.append(b)
        return out

    def _shrinks(self, ns: str, batches: list[dict], min_ratio: float) -> list[str]:
        """the batches that would remove most of a source's records: usually a broken export, not a real change"""
        now = {s["source"]: s["records"] for s in self.sources(ns)}
        out = []
        for b in batches:
            if "records" not in b:
                continue
            n, had = len(b["records"]), now.get(b["source"], 0)
            if had and n < had * min_ratio:
                out.append(f"{b['source']} has {n} records, but {had} now: the sync would remove {had - n}")
        return out

    def sync(self, ns: str, batches: list, dry_run=False, force=False, min_ratio=0.5) -> dict:
        """Each source's full set, at once: for every {source, records, relations}, its records (when the key is
        there) and its relations (likewise) replace what it sent before; then one resolve. dry_run: change nothing,
        and say what would happen. A source whose records would shrink below min_ratio of what it has is refused
        unless force (a half-empty export usually means a broken connector, not half the world gone)."""
        batches = self._batches(batches)
        shrinks = [] if force else self._shrinks(ns, batches, min_ratio)
        if dry_run:
            out = self.preview(ns, batches)
            out["shrinks"] = shrinks
            return out
        if shrinks:
            raise Invalid("; ".join(shrinks) + ". Send force if the sources really shrank.")
        for b in batches:                                  # parse everything before writing anything
            self._parse_records(ns, b.get("records") or [], b["source"], True)
            self._parse_relations(ns, b.get("relations") or [], b["source"])
        out = {"sources": {}}
        with self.lock:
            for b in batches:
                one = {}
                if "records" in b:
                    one["records"] = self.put_records(ns, b["records"], source=b["source"], replace=True, resolve=False)
                if "relations" in b:
                    one["relations"] = self.put_relations(ns, b["relations"], source=b["source"], replace=True)
                out["sources"][b["source"]] = one
            moved = any(sum(one.get("records", {}).get(k, 0) for k in ("added", "updated", "removed"))
                        for one in out["sources"].values())
            if moved or ns not in self._suggest:
                out["resolve"] = self.resolve(ns, cause={"what": "sync", "sources": [b["source"] for b in batches]})
        return out

    def preview(self, ns: str, batches: list) -> dict:
        """what a sync would do, worked out without writing anything: per source what would be added, updated,
        left alone or removed, and the ids that would be minted, merged, split off or retired"""
        batches = self._batches(batches)
        exists = bool(self.q("SELECT 1 FROM namespace WHERE name=?", ns))
        onto = self._onto_or_empty(ns)
        recs = {r.ref: r for r in self._load_records(ns)} if exists else {}
        previous = {f"{r['source']}:{r['key']}": r["entity"]
                    for r in self.q("SELECT source, key, entity FROM record WHERE ns=? AND entity IS NOT NULL", ns)}
        seq = max((r.seq for r in recs.values()), default=0)
        per: dict[str, dict] = {}
        for b in batches:
            src, one = b["source"], {}
            if "records" in b:
                rows = self._parse_records(ns, b["records"], src, True)
                c = {"added": 0, "updated": 0, "unchanged": 0, "removed": 0}
                keep = set()
                for _, key, kind, name, ids, attrs, obs, prev in rows:
                    ref = f"{src}:{key}"
                    keep.add(ref)
                    old = recs.get(ref)
                    if old and (old.kind, old.name, [list(x) for x in old.identifiers], old.attributes) == (kind, name, [list(x) for x in ids], attrs):
                        c["unchanged"] += 1
                        continue
                    c["updated" if old else "added"] += 1
                    if not old:
                        for p in prev:
                            if f"{src}:{p}" in recs:
                                recs.pop(f"{src}:{p}")
                                if f"{src}:{p}" in previous:
                                    previous[ref] = previous.pop(f"{src}:{p}")
                    seq += 1
                    recs[ref] = Record(source=src, key=key, kind=kind, name=name, identifiers=[tuple(x) for x in ids],
                                       attributes=attrs, observed_at=obs or _now_iso(), seq=old.seq if old else seq)
                for ref in [r for r, x in recs.items() if x.source == src and r not in keep]:
                    recs.pop(ref)
                    c["removed"] += 1
                one["records"] = c
            if "relations" in b:
                rows = self._parse_relations(ns, b["relations"], src)
                one["relations"] = self._relation_counts(ns, rows, src, True)[0]
            per[src] = one
        history = {r["id"]: r["merged_into"] for r in self.q("SELECT id, merged_into FROM entity WHERE ns=?", ns)}
        overrides: dict = {}
        for r in self.q("SELECT entity, field, value FROM override WHERE ns=?", ns):
            overrides.setdefault(r["entity"], {})[r["field"]] = json.loads(r["value"])
        live_ids = [r["id"] for r in self.q("SELECT id FROM entity WHERE ns=? AND merged_into IS NULL AND retired=0", ns)]
        n = iter(range(1, 10 ** 9))
        res = engine.resolve(list(recs.values()), onto, self._decisions(ns), previous, history, overrides,
                             mint=lambda: f"new-{next(n)}", live_ids=live_ids)
        existing = {r["id"]: r for r in self.q("SELECT * FROM entity WHERE ns=?", ns)}
        gone_refs: dict[str, list] = {}
        for ref, eid in previous.items():
            if ref not in res["crosswalk"]:
                gone_refs.setdefault(eid, []).append(ref)
        counts: dict[str, int] = {}
        for ev in res["events"]:
            self._describe(ev, res, existing, gone_refs, None)
            counts[ev["type"]] = counts.get(ev["type"], 0) + 1
        refused_now = sum(1 for r in self.q("SELECT detail FROM issue WHERE ns=?", ns) if not json.loads(r["detail"]).get("decided"))
        return {"dry_run": True, "sources": per,
                "entities": {"now": len(live_ids), "after": len(res["entities"])},
                "events": counts, "changes": res["events"][:500],
                "refused": {"now": refused_now, "after": sum(1 for i in res["issues"] if not i.get("decided"))}}

    # ------------------------------------------------------------------ references
    def follow(self, ns: str, eid: str) -> str | None:
        seen = set()
        while eid and eid not in seen:
            seen.add(eid)
            r = self.q("SELECT merged_into, retired FROM entity WHERE ns=? AND id=?", ns, eid)
            if not r:
                return None
            if r[0]["merged_into"]:
                eid = r[0]["merged_into"]
                continue
            return None if r[0]["retired"] else eid
        return None

    def lookup(self, ns: str, ref) -> list[str]:
        """a reference -> the live entity ids it names (several when an identifier is shared)"""
        ref = ref_string(ref)
        cache = self._refs.setdefault(ns, {})
        if ref not in cache:
            cache[ref] = self._lookup(ns, ref)
        return list(cache[ref])

    def _identifier_index(self, ns: str) -> dict:
        if ns not in self._idents:
            onto, idx = self.ontology(ns), {}
            for r in self.q("SELECT entity, identifiers FROM record WHERE ns=? AND entity IS NOT NULL", ns):
                for s, x in json.loads(r["identifiers"]):
                    idx.setdefault((s, onto.normalize(s, x)), set()).add(r["entity"])
            self._idents[ns] = idx
        return self._idents[ns]

    def _lookup(self, ns: str, ref: str) -> list[str]:
        if ENTITY_ID.match(ref):
            e = self.follow(ns, ref)
            return [e] if e else []
        m = RECORD_REF.match(ref)
        if m:
            key = self._canon_key(ns, m.group(1), m.group(2))
            r = self.q("SELECT entity FROM record WHERE ns=? AND source=? AND key=?", ns, m.group(1), key)
            return [r[0]["entity"]] if r and r[0]["entity"] else []
        m = IDENT_REF.match(ref)
        if m:
            s = m.group(1)
            return sorted(self._identifier_index(ns).get((s, self.ontology(ns).normalize(s, m.group(2))), ()))
        raise Invalid(f"reference {ref!r}: an entity id, 'source:key' or 'scheme=value'")

    def resolve_one(self, ns: str, ref) -> str | None:
        hits = self.lookup(ns, ref)
        return hits[0] if len(hits) == 1 else None

    def _record_ref_for(self, ns: str, ref) -> str:
        """a reference -> a record ref that stands for it (decisions are kept on records, so they survive merges)"""
        ref = ref_string(ref)
        m = RECORD_REF.match(ref)
        if m and not ENTITY_ID.match(ref):
            key = self._canon_key(ns, m.group(1), m.group(2))
            if self.q("SELECT 1 FROM record WHERE ns=? AND source=? AND key=?", ns, m.group(1), key):
                return f"{m.group(1)}:{key}"
            raise NotFound(f"no record {ref}")
        hits = self.lookup(ns, ref)
        if len(hits) != 1:
            raise NotFound(f"{ref} names {'no entity' if not hits else 'more than one entity'}")
        r = self.q("SELECT source, key FROM record WHERE ns=? AND entity=? ORDER BY rowid LIMIT 1", ns, hits[0])
        if not r:
            raise NotFound(f"{ref} has no records")
        return f"{r[0]['source']}:{r[0]['key']}"

    # ------------------------------------------------------------------ resolution
    def _load_records(self, ns) -> list[Record]:
        return [Record(source=r["source"], key=r["key"], kind=r["kind"] or "", name=r["name"] or "",
                       identifiers=[tuple(x) for x in json.loads(r["identifiers"])], attributes=json.loads(r["attributes"]),
                       observed_at=r["observed_at"] or "", seq=r["rowid"])
                for r in self.q("SELECT rowid, * FROM record WHERE ns=?", ns)]

    def _decisions(self, ns):
        return [(r["a"], r["b"], bool(r["same"])) for r in self.q("SELECT a, b, same FROM decision WHERE ns=? ORDER BY id", ns)]

    def resolve(self, ns: str, _depth: int = 0, cause: dict | None = None) -> dict:
        """re-resolve a namespace: -> counts and the id events it caused. cause says what led to it (a sync of one
        source, a decision): it's kept with each event."""
        with self._tx():
            self.ensure_ns(ns)
            recs = self._load_records(ns)
            previous = {f"{r['source']}:{r['key']}": r["entity"] for r in self.q("SELECT source, key, entity FROM record WHERE ns=? AND entity IS NOT NULL", ns)}
            history = {r["id"]: r["merged_into"] for r in self.q("SELECT id, merged_into FROM entity WHERE ns=?", ns)}
            overrides = {}
            for r in self.q("SELECT entity, field, value FROM override WHERE ns=?", ns):
                overrides.setdefault(r["entity"], {})[r["field"]] = json.loads(r["value"])
            decisions = self._decisions(ns)
            live_ids = [r["id"] for r in self.q("SELECT id FROM entity WHERE ns=? AND merged_into IS NULL AND retired=0", ns)]
            res = engine.resolve(recs, self.ontology(ns), decisions, previous, history, overrides, live_ids=live_ids)
            now = time.time()
            for ref, eid in res["crosswalk"].items():
                if previous.get(ref) != eid:
                    src, key = ref.split(":", 1)
                    self.db.execute("UPDATE record SET entity=? WHERE ns=? AND source=? AND key=?", (eid, ns, src, key))
            existing = {r["id"]: r for r in self.q("SELECT * FROM entity WHERE ns=?", ns)}
            changed = 0
            for eid, e in res["entities"].items():
                vals = (e["kind"], e["name"], _j(e["attributes"]), _j(e["conflicts"]), _j(e["sources"]), len(e["members"]))
                old = existing.get(eid)
                if old is None:
                    self.db.execute("INSERT INTO entity (ns, id, kind, name, attributes, conflicts, sources, members, merged_into, retired, created, updated) "
                                    "VALUES (?,?,?,?,?,?,?,?,NULL,0,?,?)", (ns, eid, *vals, now, now))
                    changed += 1
                elif (old["kind"], old["name"], old["attributes"], old["conflicts"], old["sources"], old["members"]) != vals or old["merged_into"] or old["retired"]:
                    self.db.execute("UPDATE entity SET kind=?, name=?, attributes=?, conflicts=?, sources=?, members=?, merged_into=NULL, retired=0, updated=? WHERE ns=? AND id=?",
                                    (*vals, now, ns, eid))
                    changed += 1
            gone_refs: dict[str, list] = {k: list(v) for k, v in self._gone.pop(ns, {}).items()}
            for ref, eid in previous.items():
                if ref not in res["crosswalk"]:
                    gone_refs.setdefault(eid, []).append(ref)
            for ev in res["events"]:
                self._describe(ev, res, existing, gone_refs, cause)
                if ev["type"] == "merge":
                    self.db.execute("UPDATE entity SET merged_into=?, updated=? WHERE ns=? AND id=?", (ev["into"], now, ns, ev["id"]))
                elif ev["type"] == "retire":
                    self.db.execute("UPDATE entity SET retired=1, members=0, updated=? WHERE ns=? AND id=?", (now, ns, ev["id"]))
                self.db.execute("INSERT INTO event (ns, at, type, id, detail) VALUES (?,?,?,?,?)",
                                (ns, now, ev["type"], ev["id"], _j({k: v for k, v in ev.items() if k not in ("type", "id")})))
            self.db.execute("DELETE FROM issue WHERE ns=?", (ns,))
            for i in res["issues"]:
                self.db.execute("INSERT INTO issue (ns, detail) VALUES (?,?)", (ns, _j(i)))
            self._changed(ns)
            model: dict = {}
            self._suggest[ns] = engine.suggestions(recs, res["crosswalk"], self.ontology(ns), decisions, res["entities"],
                                                   model_out=model)
            self._model[ns] = model
        counts = {}
        for ev in res["events"]:
            counts[ev["type"]] = counts.get(ev["type"], 0) + 1
        out = {"entities": len(res["entities"]), "changed": changed, "events": counts, "issues": len(res["issues"])}
        joined = self._auto_join(ns, res) if _depth < 3 else 0
        if joined:
            again = self.resolve(ns, _depth + 1, cause={"what": "auto_join", "decisions": joined})
            again["auto_joined"] = joined + again.get("auto_joined", 0)
            again["changed"] += changed
            for k, n in counts.items():
                again["events"][k] = again["events"].get(k, 0) + n
            return again
        return out

    @staticmethod
    def _describe(ev: dict, res: dict, existing: dict, gone_refs: dict, cause: dict | None) -> None:
        """add what a reader of the history needs to an event: the entity's kind and name, the records behind it,
        and what caused it"""
        eid = ev["id"]
        e = res["entities"].get(eid)
        if e is not None:
            ev["kind"], ev["name"] = e["kind"], e["name"]
            ev["records"], ev["record_count"] = e["members"][:5], len(e["members"])
        elif eid in existing:
            ev["kind"], ev["name"] = existing[eid]["kind"], existing[eid]["name"]
        if ev["type"] == "merge" and ev.get("into") in res["entities"]:
            ev["into_name"] = res["entities"][ev["into"]]["name"]
        if ev["type"] == "retire":
            ev["records"] = sorted(gone_refs.get(eid, []))[:5]
            ev["record_count"] = len(gone_refs.get(eid, []))
        if cause:
            ev["cause"] = cause

    def _auto_join(self, ns: str, res: dict) -> int:
        """With scoring.auto_join, record a "same" decision for each suggestion at least that likely. Decisions are
        kept on records like anyone's, so they show in the list, hold through syncs, and can be undone."""
        th = self.ontology(ns).scoring.get("auto_join")
        if not th:
            return 0
        first: dict = {}
        for ref, eid in sorted(res["crosswalk"].items()):
            first.setdefault(eid, ref)
        n = 0
        with self.lock:
            for sg in self._suggest.get(ns, []):
                if sg["score"] < th or sg["a"] not in first or sg["b"] not in first:
                    continue
                why = f"match probability {sg['score']:.4f}: " + ", ".join(
                    f"{e['identifier']} {e['level']} ({e['weight']:+.1f})" for e in sg.get("evidence", []))
                self.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at) VALUES (?,?,?,?,?,?,?)",
                                (ns, first[sg["a"]], first[sg["b"]], 1, AUTO, why, time.time()))
                n += 1
        return n

    def scoring_model(self, ns: str) -> dict:
        """the probabilistic model fitted at the last resolve, with its weights (empty with rules scoring)"""
        from . import scoring
        if ns not in self._model:
            self.resolve(ns)
        m = self._model.get(ns) or {}
        if not m:
            return {"model": self.ontology(ns).scoring["model"]}
        return {"model": "probabilistic", "prior": round(m["prior"], 4), "pairs": m["pairs"], "labeled": m["labeled"],
                "random_pairs": m["random_pairs"], "weights": scoring.weights_table(m), **{k: self.ontology(ns).scoring[k] for k in ("suggest_above", "auto_join")}}

    # ------------------------------------------------------------------ entities
    def _entity_row(self, r) -> dict:
        return {"id": r["id"], "kind": r["kind"], "name": r["name"], "attributes": json.loads(r["attributes"] or "{}"),
                "sources": json.loads(r["sources"] or "[]"), "records": r["members"],
                "conflicts": sorted(json.loads(r["conflicts"] or "{}"))}

    def entities(self, ns: str, kind=None, q=None, source=None, limit=100, offset=0) -> dict:
        where, args = ["ns=?", "merged_into IS NULL", "retired=0"], [ns]
        if kind is not None:
            where.append("kind=?")
            args.append(kind)
        if q:
            where.append("(name LIKE ? OR id = ? OR attributes LIKE ? OR id IN (SELECT entity FROM record WHERE ns=? AND (key LIKE ? OR name LIKE ? OR identifiers LIKE ?)))")
            like = f"%{q}%"
            args += [like, q, like, ns, like, like, like]
        if source:
            where.append("sources LIKE ?")
            args.append(f'%"{source}"%')
        w = " AND ".join(where)
        total = self.q(f"SELECT count(*) c FROM entity WHERE {w}", *args)[0]["c"]
        rows = self.q(f"SELECT * FROM entity WHERE {w} ORDER BY kind, name COLLATE NOCASE, id LIMIT ? OFFSET ?", *args, limit, offset)
        return {"total": total, "entities": [self._entity_row(r) for r in rows]}

    def entity(self, ns: str, eid: str, relations_limit=100) -> dict:
        live = self.follow(ns, eid)
        if not live:
            r = self.q("SELECT retired FROM entity WHERE ns=? AND id=?", ns, eid)
            raise NotFound(f"entity {eid} was retired: its records are gone" if r else f"no entity {eid}")
        r = self.q("SELECT * FROM entity WHERE ns=? AND id=?", ns, live)[0]
        e = self._entity_row(r)
        e["conflicts"] = json.loads(r["conflicts"] or "{}")
        if live != eid:
            e["requested"] = eid
        e["members"] = [self._record(x) for x in self.q("SELECT * FROM record WHERE ns=? AND entity=? ORDER BY rowid", ns, live)]
        e["overrides"] = {x["field"]: {"value": json.loads(x["value"]), "by": x["by"], "at": x["at"]}
                          for x in self.q("SELECT * FROM override WHERE ns=? AND entity=?", ns, live)}
        e["former_ids"] = [x["id"] for x in self.q("SELECT id FROM entity WHERE ns=? AND merged_into=?", ns, live)]
        rels = self.relations(ns, entity=live, limit=relations_limit)
        e["relations"], e["relations_total"] = rels["relations"], rels["total"]
        e["created"], e["updated"] = r["created"], r["updated"]
        return e

    def set_overrides(self, ns: str, eid: str, fields: dict, by="", resolve=True) -> dict:
        live = self.follow(ns, eid)
        if not live:
            raise NotFound(f"no entity {eid}")
        if not isinstance(fields, dict):
            raise Invalid("overrides: a mapping of field to value (null removes one)")
        with self.lock:
            for k, v in fields.items():
                if v is None:
                    self.db.execute("DELETE FROM override WHERE ns=? AND entity=? AND field=?", (ns, live, k))
                else:
                    self.db.execute("INSERT OR REPLACE INTO override (ns, entity, field, value, by, at) VALUES (?,?,?,?,?,?)",
                                    (ns, live, str(k), _j(v), by, time.time()))
            if resolve:
                self.resolve(ns, cause={"what": "override", "entity": live, "fields": sorted(fields), "by": by})
        return self.entity(ns, live)

    # ------------------------------------------------------------------ decisions and suggestions
    def decide(self, ns: str, a, b, same: bool, by="", why="", resolve=True) -> dict:
        with self.lock:
            ra, rb = self._record_ref_for(ns, a), self._record_ref_for(ns, b)
            if ra == rb:
                raise Invalid("a decision needs two different things")
            self.db.execute("DELETE FROM decision WHERE ns=? AND ((a=? AND b=?) OR (a=? AND b=?))", (ns, ra, rb, rb, ra))
            cur = self.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at) VALUES (?,?,?,?,?,?,?)",
                                  (ns, ra, rb, int(bool(same)), by, why, time.time()))
            out = {"id": cur.lastrowid, "a": ra, "b": rb, "same": bool(same)}
            if resolve:
                out["resolve"] = self.resolve(ns, cause={"what": "decision", "decision": cur.lastrowid, "same": bool(same), "by": by})
                out["entity"] = self.resolve_one(ns, ra) if same else None
        return out

    def decide_many(self, ns: str, decisions: list, by="", why="") -> dict:
        """Several decisions, then one resolve (a resolve per answer is slow on a big namespace). Each is {a, b,
        same, by?, why?}; by and why fill in where one doesn't say. -> the ids recorded and the resolve."""
        if not isinstance(decisions, list) or not decisions:
            raise Invalid("decisions: a list of {a, b, same}")
        ids = []
        with self.lock:
            for i, d in enumerate(decisions):             # check every one before recording any
                try:
                    if not isinstance(d, dict) or not isinstance(d.get("same"), bool):
                        raise Invalid("a mapping with a, b and same (true or false)")
                    self._record_ref_for(ns, d.get("a")), self._record_ref_for(ns, d.get("b"))
                except (Invalid, NotFound) as e:
                    raise type(e)(f"decisions[{i}]: {e}")
            for i, d in enumerate(decisions):
                if not isinstance(d, dict) or not isinstance(d.get("same"), bool):
                    raise Invalid(f"decisions[{i}]: a mapping with a, b and same (true or false)")
                try:
                    ids.append(self.decide(ns, d.get("a"), d.get("b"), d["same"], by=str(d.get("by") or by),
                                           why=str(d.get("why") or why), resolve=False)["id"])
                except (Invalid, NotFound) as e:
                    raise type(e)(f"decisions[{i}]: {e}")
            res = self.resolve(ns, cause={"what": "decisions", "count": len(ids), "by": by})
        return {"ids": ids, "resolve": res}

    def decisions(self, ns: str) -> list[dict]:
        return [{"id": r["id"], "a": r["a"], "b": r["b"], "same": bool(r["same"]), "by": r["by"], "why": r["why"], "at": r["at"],
                 "a_entity": self.resolve_one(ns, r["a"]), "b_entity": self.resolve_one(ns, r["b"])}
                for r in self.q("SELECT * FROM decision WHERE ns=? ORDER BY id", ns)]

    def undecide(self, ns: str, did: int, resolve=True) -> dict:
        """Remove a decision. Undoing an automatic join (scoring.auto_join) records "different" in its place,
        or the next resolve would make the same join again."""
        with self.lock:
            row = self.q("SELECT * FROM decision WHERE ns=? AND id=?", ns, did)
            if not row:
                raise NotFound(f"no decision {did}")
            self.db.execute("DELETE FROM decision WHERE ns=? AND id=?", (ns, did))
            out = {"removed": 1}
            if row[0]["by"] == AUTO and row[0]["same"]:
                cur = self.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at) VALUES (?,?,?,?,?,?,?)",
                                      (ns, row[0]["a"], row[0]["b"], 0, AUTO + " undone", f"decision {did} undone", time.time()))
                out["replaced_by"] = cur.lastrowid
            return {**out, **({"resolve": self.resolve(ns, cause={"what": "undo", "decision": did})} if resolve else {})}

    def suggestions(self, ns: str, limit=100) -> list[dict]:
        if ns not in self._suggest:
            self.resolve(ns)
        out = []
        for s in self._suggest.get(ns, [])[:limit]:
            a, b = (self.q("SELECT id, kind, name, sources FROM entity WHERE ns=? AND id=?", ns, x) for x in (s["a"], s["b"]))
            if a and b:
                out.append({**s, "a_name": a[0]["name"], "b_name": b[0]["name"], "a_kind": a[0]["kind"], "b_kind": b[0]["kind"],
                            "a_sources": json.loads(a[0]["sources"] or "[]"), "b_sources": json.loads(b[0]["sources"] or "[]")})
        return out

    def issues(self, ns: str, decided=False) -> list[dict]:
        """refused joins and relation ends that name nothing. A refusal a "different" decision explains is the
        decision working, not something to look at: it's left out unless decided=True."""
        out = [d for d in (json.loads(r["detail"]) for r in self.q("SELECT detail FROM issue WHERE ns=?", ns))
               if decided or not d.get("decided")]
        dangling = [r for r in self.relations(ns, limit=100000)["relations"] if not (r["from_entity"] and r["to_entity"])]
        out += [{"type": "dangling", "relation": r["id"], "rel_type": r["type"],
                 "ref": r["from"] if not r["from_entity"] else r["to"]} for r in dangling[:500]]
        return out

    def events(self, ns: str, since=0, limit=500, types=None, entity: str | None = None) -> list[dict]:
        """the history, oldest first. types: only these (mint, merge, split, retire). entity: only events about
        this id, or that merged into it (any reference: it's looked up first, so a former id or a record works)"""
        where, args = ["ns=?", "seq>?"], [ns, since]
        if types:
            types = [t for t in types if t]
            where.append(f"type IN ({','.join('?' * len(types))})")
            args += types
        if entity:
            ids = {entity} if ENTITY_ID.match(entity) else set()
            try:
                ids |= set(self.lookup(ns, entity))
            except Invalid:
                pass
            if ids:                                      # and the ids that merged into it
                marks = ",".join("?" * len(ids))
                ids |= {r["id"] for r in self.q(f"SELECT id FROM entity WHERE ns=? AND merged_into IN ({marks})", ns, *ids)}
            if not ids:
                return []
            marks = ",".join("?" * len(ids))
            where.append(f"(id IN ({marks}) OR " + " OR ".join("detail LIKE ?" for _ in ids) + ")")
            args += [*ids, *(f'%"{i}"%' for i in ids)]
        return [{"seq": r["seq"], "at": r["at"], "type": r["type"], "id": r["id"], **json.loads(r["detail"] or "{}")}
                for r in self.q(f"SELECT * FROM event WHERE {' AND '.join(where)} ORDER BY seq LIMIT ?", *args, limit)]

    # ------------------------------------------------------------------ relations
    def _parse_relations(self, ns: str, relations: list, source: str | None) -> list[tuple]:
        """relations as clients send them -> (source, rkey, type, from, to, attributes, valid_from, valid_to,
        confidence) rows, or Invalid with every problem"""
        onto = self._onto_or_empty(ns)
        rows, errs = [], []
        for i, r in enumerate(relations or []):
            try:
                if not isinstance(r, dict):
                    raise Invalid("a relation is a mapping")
                src = str(r.get("source") or source or "")
                if not SOURCE.match(src):
                    raise Invalid(f"source {src!r}: lowercase letters, digits, _, . or -, starting with a letter")
                rtype = str(r.get("type") or "")
                if not re.match(r"^[A-Za-z][\w.-]{0,63}$", rtype):
                    raise Invalid("type: letters, digits, _, . or -, starting with a letter")
                bad = onto.check_relation(rtype)
                if bad:
                    raise Invalid("; ".join(bad))
                a, b = ref_string(r.get("from")), ref_string(r.get("to"))
                attrs = r.get("attributes") or {}
                if not isinstance(attrs, dict):
                    raise Invalid("attributes: a mapping")
                conf = r.get("confidence")
                if conf is not None and not (isinstance(conf, (int, float)) and 0 <= conf <= 1):
                    raise Invalid("confidence: a number from 0 to 1")
                rkey = str(r.get("key") or f"{rtype}|{a}|{b}")
                rows.append((src, rkey, rtype, a, b, _j(attrs), r.get("valid_from"), r.get("valid_to"), conf))
            except Invalid as e:
                errs.append(f"relations[{i}]: {e}")
        if errs:
            raise Invalid("; ".join(errs[:50]))
        return rows

    def _relation_counts(self, ns: str, rows: list[tuple], source: str | None, replace: bool) -> tuple[dict, list, list]:
        """what writing these relations would change -> (counts, rows to write, ids to remove)"""
        existing = {(r["source"], r["rkey"]): r for r in self.q("SELECT * FROM relation WHERE ns=?", ns)}
        added = updated = unchanged = 0
        write, seen = [], set()
        for row in rows:
            seen.add((row[0], row[1]))
            old = existing.get((row[0], row[1]))
            if old is None:
                added += 1
            elif (old["type"], old["a"], old["b"], old["attributes"], old["valid_from"], old["valid_to"], old["confidence"]) == row[2:]:
                unchanged += 1
                continue
            else:
                updated += 1
            write.append(row)
        gone = [r["id"] for (src, key), r in existing.items() if replace and src == source and (src, key) not in seen]
        return {"added": added, "updated": updated, "unchanged": unchanged, "removed": len(gone)}, write, gone

    def put_relations(self, ns: str, relations: list, source: str | None = None, replace=False) -> dict:
        """Upsert relations. replace=True (with source) makes this the full set for that source. -> what changed:
        added, updated, unchanged and removed (and written: every relation in the batch, for older clients)"""
        if replace and not source:
            raise Invalid("replace needs a source: it removes that source's relations that aren't in the batch")
        rows = self._parse_relations(ns, relations, source)
        now = time.time()
        with self._tx():
            self.ensure_ns(ns)
            counts, write, gone = self._relation_counts(ns, rows, source, replace)
            for row in write:
                self.db.execute("INSERT INTO relation (ns, source, rkey, type, a, b, attributes, valid_from, valid_to, confidence, updated) "
                                "VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT (ns, source, rkey) DO UPDATE SET type=excluded.type, a=excluded.a, "
                                "b=excluded.b, attributes=excluded.attributes, valid_from=excluded.valid_from, valid_to=excluded.valid_to, "
                                "confidence=excluded.confidence, updated=excluded.updated", (ns, *row, now))
            for rid in gone:
                self.db.execute("DELETE FROM relation WHERE id=?", (rid,))
            self._synced(ns, sorted({r[0] for r in rows} | ({source} if source else set())), "relations", counts, now)
        if write or gone:
            self._refs.pop(ns, None)
        return {**counts, "written": len(rows)}

    def delete_relation(self, ns: str, rid: int) -> dict:
        if not self.db.execute("DELETE FROM relation WHERE ns=? AND id=?", (ns, rid)).rowcount:
            raise NotFound(f"no relation {rid}")
        return {"removed": 1}

    def relations(self, ns: str, entity: str | None = None, rtype: str | None = None, at: str | None = None,
                  limit=1000, offset=0) -> dict:
        """relations with both ends mapped to entities. entity: only those touching it. at: only those valid then."""
        where, args = ["ns=?"], [ns]
        if rtype:
            where.append("type=?")
            args.append(rtype)
        rows = self.q(f"SELECT * FROM relation WHERE {' AND '.join(where)} ORDER BY id", *args)
        cache: dict[str, str | None] = {}

        def ent(ref):
            if ref not in cache:
                try:
                    cache[ref] = self.resolve_one(ns, ref)
                except Invalid:
                    cache[ref] = None
            return cache[ref]

        info: dict[str, tuple] = {}

        def meta(eid):
            if eid and eid not in info:
                r = self.q("SELECT kind, name FROM entity WHERE ns=? AND id=?", ns, eid)
                info[eid] = (r[0]["kind"], r[0]["name"]) if r else ("", "")
            return info.get(eid, ("", ""))

        out = []
        for r in rows:
            fa, fb = ent(r["a"]), ent(r["b"])
            if entity and entity not in (fa, fb):
                continue
            if at and ((r["valid_from"] and r["valid_from"] > at) or (r["valid_to"] and r["valid_to"] <= at)):
                continue
            out.append({"id": r["id"], "source": r["source"], "key": r["rkey"], "type": r["type"], "from": r["a"], "to": r["b"],
                        "from_entity": fa, "to_entity": fb, "from_kind": meta(fa)[0], "to_kind": meta(fb)[0],
                        "from_name": meta(fa)[1], "to_name": meta(fb)[1], "attributes": json.loads(r["attributes"] or "{}"),
                        "valid_from": r["valid_from"], "valid_to": r["valid_to"], "confidence": r["confidence"]})
        return {"total": len(out), "relations": out[offset:offset + limit]}

    def neighbors(self, ns: str, eid: str, depth=1, rtype=None, direction="both", limit=500) -> dict:
        """entities within depth hops of one, and the relations between them"""
        start = self.follow(ns, eid)
        if not start:
            raise NotFound(f"no entity {eid}")
        rels = [r for r in self.relations(ns, rtype=rtype, limit=10 ** 9)["relations"] if r["from_entity"] and r["to_entity"]]
        seen, frontier, edges = {start: 0}, [start], {}
        for d in range(1, max(1, int(depth)) + 1):
            nxt = []
            for r in rels:
                for here, there, ok in ((r["from_entity"], r["to_entity"], direction in ("both", "out")),
                                        (r["to_entity"], r["from_entity"], direction in ("both", "in"))):
                    if ok and here in frontier:
                        edges[r["id"]] = r
                        if there not in seen and len(seen) < limit:
                            seen[there] = d
                            nxt.append(there)
            frontier = nxt
        nodes = []
        for i, d in seen.items():
            r = self.q("SELECT * FROM entity WHERE ns=? AND id=?", ns, i)
            if r:
                nodes.append({**self._entity_row(r[0]), "depth": d})
        return {"root": start, "entities": nodes, "relations": [e for e in edges.values() if e["from_entity"] in seen and e["to_entity"] in seen]}

    def graph(self, ns: str, kind=None, rtype=None, at=None) -> dict:
        """the whole namespace: entities and the relations between them (relations within one entity left out)"""
        ents = self.entities(ns, kind=kind, limit=10 ** 9)["entities"]
        ids = {e["id"] for e in ents}
        rels = [r for r in self.relations(ns, rtype=rtype, at=at, limit=10 ** 9)["relations"]
                if r["from_entity"] in ids and r["to_entity"] in ids and r["from_entity"] != r["to_entity"]]
        return {"entities": ents, "relations": rels}

    # ------------------------------------------------------------------ export and import
    def export(self, ns: str) -> dict:
        """what can't be rebuilt from the sources: the ontology, decisions and overrides (and, for a full copy,
        records and relations), with the crosswalk so ids survive a restore"""
        self.ensure_ns(ns, create=False)
        recs = self.records(ns, limit=10 ** 9)["records"]
        return {"namespace": ns, "exported_at": _now_iso(), "ontology": self.ontology(ns).doc,
                "records": [{k: r[k] for k in ("source", "key", "kind", "name", "identifiers", "attributes", "observed_at")} for r in recs],
                "relations": [{"source": r["source"], "key": r["key"], "type": r["type"], "from": r["from"], "to": r["to"],
                               "attributes": r["attributes"], "valid_from": r["valid_from"], "valid_to": r["valid_to"],
                               "confidence": r["confidence"]} for r in self.relations(ns, limit=10 ** 9)["relations"]],
                "decisions": [{k: d[k] for k in ("a", "b", "same", "by", "why")} for d in self.decisions(ns)],
                "overrides": [{"entity": r["entity"], "field": r["field"], "value": json.loads(r["value"]), "by": r["by"]}
                              for r in self.q("SELECT * FROM override WHERE ns=?", ns)],
                "crosswalk": {r["ref"]: r["entity"] for r in recs if r["entity"]},
                "merged": {r["id"]: r["merged_into"] for r in self.q("SELECT id, merged_into FROM entity WHERE ns=? AND merged_into IS NOT NULL", ns)}}

    def import_(self, ns: str, doc: dict) -> dict:
        """load an export into an empty namespace, keeping its entity ids"""
        if self.q("SELECT 1 FROM record WHERE ns=? LIMIT 1", ns):
            raise Invalid(f"namespace {ns} already has records: import into an empty one")
        with self.lock:
            self.set_ontology(ns, doc.get("ontology") or {}, resolve=False)
            self.put_records(ns, doc.get("records") or [], resolve=False)
            now = time.time()
            for ref, eid in (doc.get("crosswalk") or {}).items():
                src, key = ref.split(":", 1)
                self.db.execute("UPDATE record SET entity=? WHERE ns=? AND source=? AND key=?", (eid, ns, src, key))
                self.db.execute("INSERT OR IGNORE INTO entity (ns, id, kind, name, attributes, conflicts, sources, members, created, updated) "
                                "VALUES (?,?,?,?,?,?,?,?,?,?)", (ns, eid, "", "", "{}", "{}", "[]", 0, now, now))
            for old, into in (doc.get("merged") or {}).items():
                self.db.execute("INSERT OR IGNORE INTO entity (ns, id, kind, name, attributes, conflicts, sources, members, merged_into, created, updated) "
                                "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (ns, old, "", "", "{}", "{}", "[]", 0, into, now, now))
            for d in doc.get("decisions") or []:
                self.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at) VALUES (?,?,?,?,?,?,?)",
                                (ns, d["a"], d["b"], int(bool(d["same"])), d.get("by") or "", d.get("why") or "", now))
            for o in doc.get("overrides") or []:
                self.db.execute("INSERT OR REPLACE INTO override (ns, entity, field, value, by, at) VALUES (?,?,?,?,?,?)",
                                (ns, o["entity"], o["field"], _j(o["value"]), o.get("by") or "", now))
            self.put_relations(ns, doc.get("relations") or [])
            return self.resolve(ns, cause={"what": "import"})
