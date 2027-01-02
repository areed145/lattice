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

import contextlib
import functools
import json
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, date, datetime, timezone

from . import engine, history
from .edits import HAND, Edits
from .edits import SCHEMA as EDIT_SCHEMA
from .engine import Record
from .errors import Invalid, NotFound
from .ontology import CLASSES, Ontology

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
  valid_from TEXT, valid_to TEXT, confidence REAL, updated REAL, from_entity TEXT, to_entity TEXT,
  UNIQUE (ns, source, rkey));
CREATE TABLE IF NOT EXISTS decision (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ns TEXT, a TEXT, b TEXT, same INTEGER, by TEXT, why TEXT, at REAL,
  split INTEGER, replaced TEXT);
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
CREATE TABLE IF NOT EXISTS queue (ns TEXT, a TEXT, b TEXT, score REAL, kind TEXT, since REAL, detail TEXT,
  PRIMARY KEY (ns, a, b));
CREATE TABLE IF NOT EXISTS queue_change (seq INTEGER PRIMARY KEY AUTOINCREMENT, ns TEXT, at REAL, change TEXT, a TEXT,
  b TEXT, score REAL, detail TEXT);
CREATE INDEX IF NOT EXISTS queue_change_ns ON queue_change (ns, seq);
CREATE TABLE IF NOT EXISTS record_ident (ns TEXT, source TEXT, key TEXT, scheme TEXT, value TEXT);
CREATE INDEX IF NOT EXISTS record_ident_value ON record_ident (ns, scheme, value);
CREATE INDEX IF NOT EXISTS record_ident_record ON record_ident (ns, source, key);
CREATE INDEX IF NOT EXISTS queue_b ON queue (ns, b);
CREATE TABLE IF NOT EXISTS pending (ns TEXT, what TEXT, value TEXT);
CREATE TABLE IF NOT EXISTS record_gone (ns TEXT, source TEXT, key TEXT, entity TEXT, PRIMARY KEY (ns, source, key));
CREATE INDEX IF NOT EXISTS pending_ns ON pending (ns);
"""
# made after the migration below, which adds the columns they index to an older database
INDEXES = """
CREATE INDEX IF NOT EXISTS relation_from ON relation (ns, from_entity, type);
CREATE INDEX IF NOT EXISTS relation_to ON relation (ns, to_entity, type);
CREATE INDEX IF NOT EXISTS entity_kind ON entity (ns, kind);
CREATE INDEX IF NOT EXISTS entity_merged ON entity (ns, merged_into);
CREATE INDEX IF NOT EXISTS relation_a ON relation (ns, a);
CREATE INDEX IF NOT EXISTS relation_b ON relation (ns, b);
CREATE INDEX IF NOT EXISTS relation_akey ON relation (ns, a_key);
CREATE INDEX IF NOT EXISTS relation_bkey ON relation (ns, b_key);
"""


def _as_text(name: str, v) -> str | None:
    """a date as a source sends it. A year can come as a number"""
    if v is None or isinstance(v, str):
        return v
    if isinstance(v, bool) or not isinstance(v, (int, date)):
        raise Invalid(f"{name}: a date as text, such as 2026-12-26")
    return str(v) if isinstance(v, int) else v.isoformat()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _renamed(names: dict[str, str], d: dict) -> dict:
    """a decision with its records' new names"""
    return {**d, "a": names.get(d["a"], d["a"]), "b": names.get(d["b"], d["b"])}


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
QUEUE_MAX = 50000                     # the most open suggestions kept at once
BANDS = (("high", 0.9), ("medium", 0.7), ("low", 0.0))   # confidence bands: a score at least this is in the band
QUEUE_SORTS = ("score", "uncertain", "impact", "oldest")


def band(score: float) -> str:
    return next(name for name, lo in BANDS if score >= lo)


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db_path = path
        self.lock = threading.RLock()             # held for each use of the connection: its threads would mix up answers
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        had_pending = bool(self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pending'").fetchall())
        self.db.executescript(SCHEMA + EDIT_SCHEMA)
        if not had_pending:                       # from before writes were noted: resolve each namespace whole, once
            self.db.execute("INSERT INTO pending (ns, what, value) SELECT name, 'whole', '' FROM namespace")
        cols = {r["name"] for r in self.q("PRAGMA table_info(relation)")}
        added = "from_entity" not in cols
        if added:                                 # a database from before relation ends were stored
            self.db.execute("ALTER TABLE relation ADD COLUMN from_entity TEXT")
            self.db.execute("ALTER TABLE relation ADD COLUMN to_entity TEXT")
        keyed = "a_key" not in cols
        if keyed:                                 # from before identifier ends were kept normalized
            self.db.execute("ALTER TABLE relation ADD COLUMN a_key TEXT")
            self.db.execute("ALTER TABLE relation ADD COLUMN b_key TEXT")
        if "by" not in cols:                      # from before people added relations by hand
            self.db.execute("ALTER TABLE relation ADD COLUMN by TEXT")
        cols = {r["name"] for r in self.q("PRAGMA table_info(decision)")}
        for col in ("split INTEGER", "replaced TEXT"):       # from before a split was one decision
            if col.split()[0] not in cols:
                self.db.execute(f"ALTER TABLE decision ADD COLUMN {col}")
        self.db.executescript(INDEXES)
        self.edits = Edits(self)                  # what people change by hand
        self._tx_depth = 0                        # how many Tx are open on this thread (see _tx)
        self._onto: dict[str, Ontology] = {}
        self._suggest: dict[str, list] = {}
        self._refs: dict[str, dict] = {}          # ns -> {ref: [entity ids]}, until the next write that moves things
        self._hier: dict[str, dict] = {}          # ns -> {hierarchy: its check}, until relations or entities change
        self._model: dict[str, dict] = {}         # the fitted probabilistic model, per namespace
        self._queue: dict[str, list] = {}         # ns -> the open suggestions with both sides described, until the next resolve
        self._similar: dict[str, dict] = {}       # ns -> {scheme: SimilarIndex}, built when a scoped resolve needs one
        self._live: dict[str, int] = {}           # ns -> how many live entities, kept up by scoped resolves
        self.always_full = False                  # resolve every namespace whole every time (tests compare the two)
        for r in self.q("SELECT name FROM namespace"):
            ns = r["name"]
            if self.q("SELECT 1 FROM record WHERE ns=? LIMIT 1", ns) and not self.q("SELECT 1 FROM record_ident WHERE ns=? LIMIT 1", ns):
                self._reindex(ns)                 # a database from before the identifier table
            if added or keyed:
                self.relink(ns)

    def _changed(self, ns: str) -> None:
        """forget what was worked out from the records: they, the ontology or the crosswalk changed"""
        self._refs.pop(ns, None)
        self._hier.pop(ns, None)

    # ------------------------------------------------------------------ helpers
    def ping(self) -> None:
        """check the database answers, on a connection of its own, so a health check never waits for (or steps
        into) a write in progress"""
        if self.db_path == ":memory:":
            return
        db = sqlite3.connect(self.db_path, timeout=5)
        try:
            db.execute("SELECT 1").fetchall()
        finally:
            db.close()

    def q(self, sql, *args):
        """every row of one read. It holds the lock from the query to the last row: two threads that run the same SQL
        share one prepared statement, so without it a read could fail or be given the other's rows"""
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def _tx(self):
        store = self

        class Tx:
            """one transaction; a Tx opened inside another joins it, so the outer one commits or rolls back all"""
            def __enter__(self):
                store.lock.acquire()
                try:
                    if store._tx_depth == 0:
                        store.db.execute("BEGIN IMMEDIATE")
                    store._tx_depth += 1
                except BaseException:                # __exit__ won't run, so the lock is let go here
                    store.lock.release()
                    raise

            def __exit__(self, et, ev, tb):
                try:
                    store._tx_depth -= 1
                    if store._tx_depth == 0:
                        try:
                            if not et:
                                store.db.execute("COMMIT")
                        finally:                     # after an error, a failed COMMIT's too; SQLite may have done it itself
                            if store.db.in_transaction:
                                store.db.execute("ROLLBACK")
                finally:
                    store.lock.release()
        return Tx()

    @contextlib.contextmanager
    def _deciding(self, ns: str) -> Iterator[None]:
        """one transaction for a decision and its resolve. If it fails part way, nothing in memory describes it either"""
        try:
            with self._tx():
                yield
        except (Invalid, NotFound):                          # refused before anything was written
            raise
        except Exception:
            self._forget(ns)
            raise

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
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO namespace (name, ontology, created) VALUES (?, '{}', ?)", (ns, time.time()))

    def ontology(self, ns: str) -> Ontology:
        if ns not in self._onto:
            row = self.q("SELECT ontology FROM namespace WHERE name=?", ns)
            self._onto[ns] = Ontology(json.loads(row[0]["ontology"]) if row else {})
        return self._onto[ns]

    def set_ontology(self, ns: str, doc: dict, resolve=True) -> dict:
        o = Ontology(doc)        # raises ValueError with every problem
        written = json.dumps(doc or {}, separators=(",", ":"), default=str)     # as it is: the order says which hierarchy is the physical one
        with self.lock:
            self.ensure_ns(ns)
            self.db.execute("UPDATE namespace SET ontology=? WHERE name=?", (written, ns))
            self._onto[ns] = o
            self._reindex(ns)
            self._note(ns, [("whole", "")])         # new rules can move anything: the next resolve is whole
            self.relink(ns)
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
        for c in self.kind_links(ns):
            if not o.allows(c["type"], c["from_kind"], c["to_kind"]) and len(bad_links) < 500:
                for r in self.q("SELECT r.id FROM relation r JOIN entity ea ON ea.ns=r.ns AND ea.id=r.from_entity "
                                "JOIN entity eb ON eb.ns=r.ns AND eb.id=r.to_entity WHERE r.ns=? AND r.type=? AND ea.kind=? "
                                "AND eb.kind=? ORDER BY r.id LIMIT ?", ns, c["type"], c["from_kind"], c["to_kind"], 500 - len(bad_links)):
                    bad_links.append({"id": r["id"], "type": c["type"], "from_kind": c["from_kind"], "to_kind": c["to_kind"]})
        return {"ontology": o.doc,
                "kinds": {k: {"entities": n, "declared": k in o.kinds} for k, n in sorted(kinds.items())},
                "relations": {k: {"relations": n, "declared": k in o.relations} for k, n in sorted(rtypes.items())},
                "identifiers": {k: {"records": n, "declared": k in o.identifiers, "match": o.scheme(k)["match"]} for k, n in sorted(schemes.items())},
                "links": self.kind_links(ns),
                "hierarchies": {n: {"relations": h["relations"], "direction": h["direction"]} for n, h in o.hierarchies.items()},
                "undeclared": {"kinds": sorted(k for k in kinds if k and k not in o.kinds),
                               "relations": sorted(k for k in rtypes if k not in o.relations),
                               "identifiers": sorted(k for k in schemes if k not in o.identifiers)},
                "disallowed_relations": bad_links[:500]}

    def kind_links(self, ns: str) -> list[dict]:
        """how kinds connect in the data: each relation type with the kinds at its ends, and how many"""
        return [dict(r) for r in self.q(
            "SELECT r.type type, coalesce(ea.kind, '') from_kind, coalesce(eb.kind, '') to_kind, count(*) relations "
            "FROM relation r JOIN entity ea ON ea.ns=r.ns AND ea.id=r.from_entity JOIN entity eb ON eb.ns=r.ns AND eb.id=r.to_entity "
            "WHERE r.ns=? GROUP BY 1, 2, 3 ORDER BY 1, 2, 3", ns)]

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
        if replace and source == HAND:
            raise Invalid(f"{HAND} is what people added here: a load can't replace it")
        rows = self._parse_records(ns, records, source, replace)
        now = time.time()
        with self._tx():
            self.ensure_ns(ns)
            added = updated = unchanged = removed = 0
            touched, carried_ents = set(), set()
            take, then = self.edits.hold_back(ns, rows, source if replace else None)      # what a person retired stays away
            for src, key, kind, name, ids, attrs, obs, prev in take:
                old = self.q("SELECT kind, name, identifiers, attributes, observed_at FROM record WHERE ns=? AND source=? AND key=?", ns, src, key)
                vals = (kind, name, _j(ids), _j(attrs), obs or _now_iso())
                if old and (old[0]["kind"], old[0]["name"], old[0]["identifiers"], old[0]["attributes"]) == vals[:4]:
                    unchanged += 1
                    continue
                touched.add(f"{src}:{key}")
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
                            carried_ents.add(carried)
                            touched.add(f"{src}:{p}")
                            self.db.execute("DELETE FROM record WHERE ns=? AND source=? AND key=?", (ns, src, p))
                    for p in prev if carried is None else ():      # gone and renamed: it may come back under this key
                        self.db.execute("UPDATE OR IGNORE record_gone SET key=? WHERE ns=? AND source=? AND key=?", (key, ns, src, p))
                    self.db.execute("INSERT INTO record (ns, source, key, kind, name, identifiers, attributes, observed_at, updated, entity) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                    (ns, src, key, *vals, now, carried))
                    if carried is not None:
                        self.db.execute("DELETE FROM record_gone WHERE ns=? AND source=? AND key=?", (ns, src, key))
                    # a key used again names this record now, not the one it was renamed to
                    self.db.execute("DELETE FROM record_alias WHERE ns=? AND source=? AND old_key=?", (ns, src, key))
                self._follow_rename(ns, src, key, prev)
            then()
            if replace:
                keep = {k for s, k, *_ in rows}
                for r in self.q("SELECT key, entity FROM record WHERE ns=? AND source=?", ns, source):
                    if r["key"] not in keep:
                        self._remove_record(ns, source, r["key"], r["entity"])
                        touched.add(f"{source}:{r['key']}")
                        removed += 1
            if touched:
                self._touch(ns, refs=touched, ents=carried_ents, keys=self._reindex_refs(ns, touched))
        out = {"added": added, "updated": updated, "unchanged": unchanged, "removed": removed}
        if len(take) < len(rows):
            out["held_back"] = len(rows) - len(take)
        self._synced(ns, sorted({r[0] for r in rows} | ({source} if source else set())), "records", out, now)
        if added or updated or removed:
            self._changed(ns)
        if resolve and (added or updated or removed):
            out["resolve"] = self.resolve(ns, cause=cause or {"what": "records", "source": source or ", ".join(sorted({r[0] for r in rows}))})
        return out

    def _follow_rename(self, ns: str, source: str, key: str, prev: list[str]) -> None:
        """what named a record by a key it had before names it by the one it has now"""
        for p in prev:
            if p != key:
                self.db.execute("INSERT OR REPLACE INTO record_alias (ns, source, old_key, key) VALUES (?,?,?,?)", (ns, source, p, key))
                # decisions are kept on record refs: move them to the new key, or a rename would undo them
                for col in ("a", "b"):
                    self.db.execute(f"UPDATE decision SET {col}=? WHERE ns=? AND {col}=?", (f"{source}:{key}", ns, f"{source}:{p}"))
                self._set_aside(ns, functools.partial(_renamed, {f"{source}:{p}": f"{source}:{key}"}))

    def _remove_record(self, ns: str, source: str, key: str, entity: str | None) -> None:
        """delete a record, and remember which entity it was, in case it comes back"""
        self.db.execute("DELETE FROM record WHERE ns=? AND source=? AND key=?", (ns, source, key))
        self._note(ns, [("gone", _j([entity, f"{source}:{key}"]))])
        if entity:
            self.db.execute("INSERT OR REPLACE INTO record_gone (ns, source, key, entity) VALUES (?,?,?,?)", (ns, source, key, entity))

    def _bring_back(self, ns: str, refs: set[str] | None) -> None:
        """Records that are there again after a load without them are the entity they were, unless other records are that
        entity now: then their identifiers say what they are, as for any record. Done as a resolve starts, when every
        source has sent what it has and removed what it hasn't. refs: the records written since the last one, or None
        to look at every one."""
        sql = ("SELECT r.rowid, r.source, r.key, r.entity, g.entity was FROM record_gone g JOIN record r ON r.ns=g.ns AND "
               "r.source=g.source AND r.key=g.key WHERE g.ns=?")
        if refs is None:
            rows = self.q(sql, ns)
        else:
            rows = [r for ref in refs for r in self.q(f"{sql} AND g.source=? AND g.key=?", ns, *ref.split(":", 1))]
        rows.sort(key=lambda r: r["rowid"])
        back = []
        for r in rows:
            eid = None if r["entity"] else self._merged_to(ns, r["was"])
            if eid and not self.q("SELECT 1 FROM record WHERE ns=? AND entity=? LIMIT 1", ns, eid):
                back.append((eid, ns, r["source"], r["key"]))
        self.db.executemany("UPDATE record SET entity=? WHERE ns=? AND source=? AND key=?", back)
        self.db.executemany("DELETE FROM record_gone WHERE ns=? AND source=? AND key=?", [(ns, r["source"], r["key"]) for r in rows])

    def _synced(self, ns: str, sources: list, what: str, counts: dict, at: float) -> None:
        """remember when each source last sent its records or relations, and what changed"""
        with self.lock:
            for src in sources:
                self.db.execute("INSERT OR REPLACE INTO source_sync (ns, source, what, at, counts) VALUES (?,?,?,?,?)",
                                (ns, src, what, at, _j(counts if len(sources) == 1 else {})))

    def delete_record(self, ns: str, source: str, key: str, resolve=True) -> dict:
        with self.lock:
            old = self.q("SELECT entity FROM record WHERE ns=? AND source=? AND key=?", ns, source, key)
            if not old and self.edits.dropped(ns, source, key):
                return {"removed": 0, "held_back": 1}
            if not old:
                raise NotFound(f"no record {source}:{key}")
            self._remove_record(ns, source, key, old[0]["entity"])
            self._touch(ns, refs=[f"{source}:{key}"], keys=self._reindex_refs(ns, [f"{source}:{key}"]))
            self._changed(ns)
            return {"removed": 1, **({"resolve": self.resolve(ns, cause={"what": "delete", "record": f"{source}:{key}"})} if resolve else {})}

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
        try:
            return self._sync(ns, batches, out)
        except Exception:
            self._forget(ns)
            raise

    def _sync(self, ns: str, batches: list, out: dict) -> dict:
        with self._tx():                                   # every source or none
            for b in batches:
                one = out["sources"][b["source"]] = {}
                if "records" in b:
                    one["records"] = self.put_records(ns, b["records"], source=b["source"], replace=True, resolve=False)
            for b in batches:                              # then the relations, which can name any source's records by a new key
                if "relations" in b:
                    out["sources"][b["source"]]["relations"] = self.put_relations(ns, b["relations"], source=b["source"], replace=True)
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
        gone = {(r["source"], r["key"]): r["entity"] for r in self.q("SELECT source, key, entity FROM record_gone WHERE ns=?", ns)}
        back: list[tuple[str, str]] = []             # records that are there again, and what they were: as _bring_back does
        renamed: dict[str, str] = {}
        for b in batches:
            src, one = b["source"], {}
            if "records" in b:
                if src == HAND:
                    raise Invalid(f"{HAND} is what people added here: a load can't replace it")
                sent = self._parse_records(ns, b["records"], src, True)
                back_off = self.edits.held_as(ns, sent, True)
                rows = [r for i, r in enumerate(sent) if i not in back_off]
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
                            renamed[f"{src}:{p}"] = ref
                            if f"{src}:{p}" in recs:
                                recs.pop(f"{src}:{p}")
                                if f"{src}:{p}" in previous:
                                    previous[ref] = previous.pop(f"{src}:{p}")
                        if ref not in previous and (was := next((gone[src, p] for p in [key, *prev] if (src, p) in gone), None)):
                            back.append((ref, was))
                    seq += 1
                    recs[ref] = Record(source=src, key=key, kind=kind, name=name, identifiers=[tuple(x) for x in ids],
                                       attributes=attrs, observed_at=obs or _now_iso(), seq=old.seq if old else seq)
                for ref in [r for r, x in recs.items() if x.source == src and r not in keep]:
                    recs.pop(ref)
                    c["removed"] += 1
                if len(rows) < len(sent):
                    c["held_back"] = len(sent) - len(rows)
                one["records"] = c
            if "relations" in b:
                rows = self._parse_relations(ns, b["relations"], src)
                one["relations"] = self._relation_changes(ns, rows, src, True, renamed).counts
            per[src] = one
        held = {previous[x] for x in recs if x in previous}
        for ref, was in back:
            eid = self._merged_to(ns, was)
            if ref in recs and eid and eid not in held:
                previous[ref] = eid
        history = {r["id"]: r["merged_into"] for r in self.q("SELECT id, merged_into FROM entity WHERE ns=?", ns)}
        overrides: dict = {}
        for r in self.q("SELECT entity, field, value FROM override WHERE ns=?", ns):
            overrides.setdefault(r["entity"], {})[r["field"]] = json.loads(r["value"])
        live_ids = [r["id"] for r in self.q("SELECT id FROM entity WHERE ns=? AND merged_into IS NULL AND retired=0", ns)]
        n = iter(range(1, 10 ** 9))
        res = engine.resolve(list(recs.values()), onto, self._decisions(ns), previous, history, overrides,
                             mint=lambda: f"new-{next(n)}", live_ids=live_ids, splits=self._splits(ns))
        existing = {r["id"]: r for r in self.q("SELECT * FROM entity WHERE ns=?", ns)}
        self._returned(res, existing)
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
    def _merged_to(self, ns: str, eid: str) -> str | None:
        """an entity id -> the one it was merged into, if any, live or retired; None for an id nobody has"""
        seen = set()
        while eid not in seen:
            seen.add(eid)
            r = self.q("SELECT merged_into FROM entity WHERE ns=? AND id=?", ns, eid)
            if not r:
                return None
            if not r[0]["merged_into"]:
                return eid
            eid = r[0]["merged_into"]
        return None

    def follow(self, ns: str, eid: str) -> str | None:
        """an entity id -> the live one it is now, or None"""
        last = self._merged_to(ns, eid)
        return last if last and not self.q("SELECT 1 FROM entity WHERE ns=? AND id=? AND retired=1", ns, last) else None

    def lookup(self, ns: str, ref) -> list[str]:
        """a reference -> the live entity ids it names (several when an identifier is shared)"""
        ref = ref_string(ref)
        cache = self._refs.setdefault(ns, {})
        if ref not in cache:
            cache[ref] = self._lookup(ns, ref)
        return list(cache[ref])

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
            return self._ident_entities(ns, s, self.ontology(ns).normalize(s, m.group(2)))
        raise Invalid(f"reference {ref!r}: an entity id, 'source:key' or 'scheme=value'")

    def match(self, ns: str, text: str, scheme: str | None = None, prefix: str = "", classes=(), limit: int = 5) -> list[dict]:
        """The things that words written somewhere else could mean, best first, each with a score and why. It joins nothing:
        whoever asks shows them to a person. ``prefix`` is what the identifiers in ``scheme`` start with that nobody writes down,
        such as the site's name."""
        if bad := [c for c in classes if c not in CLASSES]:
            raise Invalid(f"class {bad[0]!r}: one of {', '.join(CLASSES)}")
        if not engine.plain(text):
            return []
        where, args = "e.ns=? AND e.merged_into IS NULL AND e.retired=0", [ns]
        if classes:
            kinds = [k for c in classes for k in self.ontology(ns).kinds_of(c)]
            where += f" AND e.kind IN ({','.join('?' * len(kinds))})"
            args += kinds
        called: dict = {}
        for r in self.q(f"SELECT e.*, r.identifiers AS ids FROM entity e LEFT JOIN record r ON r.ns=e.ns AND r.entity=e.id WHERE {where}", *args):
            row, codes = called.setdefault(r["id"], (r, set()))
            for in_scheme, value in json.loads(r["ids"] or "[]"):
                if (scheme is None or in_scheme == scheme) and value.lower().startswith(prefix.lower()):
                    codes.add(value[len(prefix):])
        found = []
        for eid, (row, codes) in called.items():
            if prefix and not codes:
                continue
            description = json.loads(row["attributes"] or "{}").get("description")
            score, why = engine.could_mean(text, [*sorted(codes), *([row["name"]] if row["name"] else [])], str(description or ""), row["kind"].replace("_", " "))
            if score >= engine.COULD_MEAN:
                found.append({"id": eid, "kind": row["kind"], "class": self.ontology(ns).class_of(row["kind"]), "name": row["name"],
                              "description": description, "score": round(score, 3), "why": why})
        return sorted(found, key=lambda x: (-x["score"], x["name"] or "", x["id"]))[:limit]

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

    # ------------------------------------------------------------------ the identifier table and what changed
    def _ident_rows(self, ns: str, onto: Ontology, source: str, key: str, identifiers) -> list[tuple]:
        ids = json.loads(identifiers) if isinstance(identifiers, str) else identifiers
        out = set()
        for sch, v in ids:
            nv = onto.normalize(sch, v)
            if nv != "":
                out.add((ns, source, key, sch, nv))
        return sorted(out)

    def _reindex(self, ns: str) -> None:
        """rebuild the identifier table for a namespace (its ontology's normalizers changed, or it's new)"""
        onto = self.ontology(ns)
        self.db.execute("DELETE FROM record_ident WHERE ns=?", (ns,))
        rows = []
        for r in self.q("SELECT source, key, identifiers FROM record WHERE ns=?", ns):
            rows += self._ident_rows(ns, onto, r["source"], r["key"], r["identifiers"])
        self.db.executemany("INSERT INTO record_ident (ns, source, key, scheme, value) VALUES (?,?,?,?,?)", rows)
        self._similar.pop(ns, None)

    def _reindex_refs(self, ns: str, refs) -> set:
        """bring the identifier table up to date for these records (written, changed or deleted) -> the (scheme,
        value) keys they had before or have now"""
        onto, keys, rows = self.ontology(ns), set(), []
        for ref in refs:
            src, key = ref.split(":", 1)
            for r in self.q("SELECT scheme, value FROM record_ident WHERE ns=? AND source=? AND key=?", ns, src, key):
                keys.add((r["scheme"], r["value"]))
            self.db.execute("DELETE FROM record_ident WHERE ns=? AND source=? AND key=?", (ns, src, key))
            cur = self.q("SELECT identifiers FROM record WHERE ns=? AND source=? AND key=?", ns, src, key)
            if cur:
                rows += self._ident_rows(ns, onto, src, key, cur[0]["identifiers"])
        self.db.executemany("INSERT INTO record_ident (ns, source, key, scheme, value) VALUES (?,?,?,?,?)", rows)
        keys |= {(r[3], r[4]) for r in rows}
        return keys

    def _touch(self, ns: str, refs=(), ents=(), keys=()) -> None:
        """note what a write changed, for the next resolve to start from"""
        self._note(ns, [("ref", r) for r in refs] + [("ent", e) for e in ents if e] + [("key", _j(list(k))) for k in keys])

    def _note(self, ns: str, rows: list) -> None:
        """keep notes for the next resolve in the database, with the write, so a restart loses none"""
        if rows:
            self.db.executemany("INSERT INTO pending (ns, what, value) VALUES (?,?,?)", [(ns, w, v) for w, v in rows])

    def _pending(self, ns: str) -> tuple[dict | None, dict]:
        """take the notes the writes since the last resolve left -> ({refs, ents, keys}, or None when the next
        resolve must be whole; {entity id: refs of its records deleted since})"""
        dirty: dict | None = {"refs": set(), "ents": set(), "keys": set()}
        gone: dict[str, list] = {}
        for r in self.q("SELECT what, value FROM pending WHERE ns=?", ns):
            if r["what"] == "whole":
                dirty = None
            elif dirty is not None and r["what"] == "ref":
                dirty["refs"].add(r["value"])
            elif dirty is not None and r["what"] == "ent":
                dirty["ents"].add(r["value"])
            elif dirty is not None and r["what"] == "key":
                dirty["keys"].add(tuple(json.loads(r["value"])))
            if r["what"] == "gone":
                eid, ref = json.loads(r["value"])
                if eid:
                    gone.setdefault(eid, []).append(ref)
        self.db.execute("DELETE FROM pending WHERE ns=?", (ns,))
        return dirty, gone

    def _ident_entities(self, ns: str, scheme: str, value: str) -> list[str]:
        """the entities with a record that has this identifier (value already normalized)"""
        return [r["entity"] for r in self.q(
            "SELECT DISTINCT r.entity FROM record_ident i JOIN record r ON r.ns=i.ns AND r.source=i.source AND r.key=i.key "
            "WHERE i.ns=? AND i.scheme=? AND i.value=? AND r.entity IS NOT NULL ORDER BY r.entity", ns, scheme, value)]

    def _in(self, sql: str, ns: str, items, size: int = 400) -> list:
        """run sql (with one "{}" for a list of ?) over items in chunks -> every row"""
        items, out = list(items), []
        for i in range(0, len(items), size):
            chunk = items[i:i + size]
            out += self.q(sql.format(",".join("?" * len(chunk))), ns, *chunk)
        return out

    def _records_at(self, ns: str, refs) -> list:
        """the record rows for these refs (those that exist)"""
        out = []
        by_src: dict[str, list] = {}
        for ref in refs:
            src, key = ref.split(":", 1)
            by_src.setdefault(src, []).append(key)
        for src, keys in by_src.items():
            for i in range(0, len(keys), 400):
                chunk = keys[i:i + 400]
                out += self.q(f"SELECT rowid, * FROM record WHERE ns=? AND source=? AND key IN ({','.join('?' * len(chunk))})",
                              ns, src, *chunk)
        return out

    def _scope(self, ns: str, dirty: dict, gone_ents: dict, decisions) -> tuple[set, set]:
        """Every record a resolve must look at, given what changed -> (record refs, entity ids they had or that the
        writes named). A record is in scope when it changed, or shares an exact identifier with one in scope, or
        belonged to an entity in scope, or a "same" decision ties it to one in scope. Nothing outside can join, split
        or change: every join is through an exact identifier or a "same" decision, and an id only moves between
        clusters that held its records."""
        onto = self.ontology(ns)
        exact_cache: dict[str, bool] = {}

        def is_exact(sch):
            if sch not in exact_cache:
                exact_cache[sch] = onto.scheme(sch)["match"] == "exact"
            return exact_cache[sch]
        same: dict[str, set] = {}
        for a, b, ok in decisions:
            if ok:
                same.setdefault(a, set()).add(b)
                same.setdefault(b, set()).add(a)
        refs, ents, keys = set(), set(), set()
        todo_refs = set(dirty["refs"])
        todo_ents = set(dirty["ents"]) | set(gone_ents)
        todo_keys = {k for k in dirty["keys"] if is_exact(k[0])}
        while todo_refs or todo_ents or todo_keys:
            new_refs = set()
            for sch, v in todo_keys - keys:
                new_refs |= {f"{r['source']}:{r['key']}" for r in
                             self.q("SELECT source, key FROM record_ident WHERE ns=? AND scheme=? AND value=?", ns, sch, v)}
            keys |= todo_keys
            fresh = todo_ents - ents
            ents |= fresh
            new_refs |= {f"{r['source']}:{r['key']}" for r in self._in("SELECT source, key FROM record WHERE ns=? AND entity IN ({})", ns, fresh)}
            new_refs |= todo_refs
            new_refs -= refs
            todo_refs, todo_ents, todo_keys = set(), set(), set()
            if not new_refs:
                break
            rows = self._records_at(ns, new_refs)
            refs |= new_refs
            for r in rows:
                if r["entity"]:
                    todo_ents.add(r["entity"])
            for ref in new_refs:
                todo_refs |= same.get(ref, set()) - refs
                src, key = ref.split(":", 1)
                for k in self.q("SELECT scheme, value FROM record_ident WHERE ns=? AND source=? AND key=?", ns, src, key):
                    if is_exact(k["scheme"]):
                        todo_keys.add((k["scheme"], k["value"]))
            todo_keys -= keys
            todo_ents -= ents
        return refs, ents

    def _history_for(self, ns: str, ids: set) -> dict:
        """{id: merged_into} for these ids, the ids they were merged into, and the ids merged into any of them"""
        hist: dict = {}
        todo = set(ids)
        while todo:
            rows = self._in("SELECT id, merged_into FROM entity WHERE ns=? AND id IN ({})", ns, todo - set(hist))
            todo = set()
            for r in rows:
                hist[r["id"]] = r["merged_into"]
                if r["merged_into"] and r["merged_into"] not in hist:
                    todo.add(r["merged_into"])
        todo = set(hist)
        while todo:
            rows = self._in("SELECT id, merged_into FROM entity WHERE ns=? AND merged_into IN ({})", ns, todo)
            todo = {r["id"] for r in rows if r["id"] not in hist}
            for r in rows:
                hist[r["id"]] = r["merged_into"]
        return hist

    def _mint(self, ns: str):
        def mint():
            while True:
                eid = engine.new_id()
                if not self.q("SELECT 1 FROM entity WHERE ns=? AND id=?", ns, eid):
                    return eid
        return mint

    def _resolve_scope(self, ns: str, dirty: dict, gone_ents: dict, decisions, cause, now: float) -> tuple[dict, int, dict]:
        """resolve only what the writes since the last resolve could have moved -> (the engine's result, entities
        changed, how much was looked at)"""
        onto = self.ontology(ns)
        refs, ents = self._scope(ns, dirty, gone_ents, decisions)
        rows = self._records_at(ns, refs)
        recs = self._as_records(rows)
        previous = {f"{r['source']}:{r['key']}": r["entity"] for r in rows if r["entity"]}
        history = self._history_for(ns, set(previous.values()) | ents)
        ours = set(previous.values()) | ents
        live_ids = [i for i, into in history.items() if into is None and i in ours]
        live_ids = [r["id"] for r in self._in("SELECT id FROM entity WHERE ns=? AND retired=0 AND merged_into IS NULL AND id IN ({})", ns, live_ids)]
        overrides: dict = {}
        for r in self._in("SELECT entity, field, value FROM override WHERE ns=? AND entity IN ({})", ns, history):
            overrides.setdefault(r["entity"], {})[r["field"]] = json.loads(r["value"])
        res = engine.resolve(recs, onto, decisions, previous, history, overrides, mint=self._mint(ns), live_ids=live_ids,
                             splits=self._splits(ns))
        prev_live = set(live_ids)
        changed = self._apply(ns, previous, res, gone_ents, cause, now)
        touched_ids = prev_live | set(res["entities"]) | {ev["id"] for ev in res["events"]}
        keys = set(dirty["keys"])
        for r in recs:
            for sch, v in r.identifiers:
                nv = onto.normalize(sch, v)
                if nv != "":
                    keys.add((sch, nv))
        self._relink_scope(ns, refs, touched_ids, keys)
        for i in range(0, len(sorted(refs)), 200):
            chunk = sorted(refs)[i:i + 200]
            marks = ",".join("?" * len(chunk))
            self.db.execute(f"DELETE FROM issue WHERE ns=? AND (json_extract(detail, '$.a') IN ({marks}) OR json_extract(detail, '$.b') IN ({marks}))",
                            (ns, *chunk, *chunk))
        for i in res["issues"]:
            self.db.execute("INSERT INTO issue (ns, detail) VALUES (?,?)", (ns, _j(i)))
        self._suggest_scope(ns, res, recs, touched_ids, keys, decisions, cause, now)
        return res, changed, {"records": len(refs), "entities": len(res["entities"]),
                              "live_change": len(res["entities"]) - len(prev_live)}

    @staticmethod
    def _ref_key(onto: Ontology, ref: str) -> str | None:
        """an identifier reference's normalized form ("serial=SN40123"), or None for an entity id or a record"""
        if ENTITY_ID.match(ref) or RECORD_REF.match(ref):
            return None
        m = IDENT_REF.match(ref)
        return f"{m.group(1)}={onto.normalize(m.group(1), m.group(2))}" if m else None

    def _relink_scope(self, ns: str, refs: set, ids: set, keys: set) -> int:
        """map again the ends of the relations a scoped resolve could have moved: those whose ends were or are one
        of these entities, name one of these records (or an old key of one), or name one of these identifiers"""
        aliases = set()
        for ref in refs:
            src, key = ref.split(":", 1)
            aliases |= {f"{src}:{r['old_key']}" for r in self.q("SELECT old_key FROM record_alias WHERE ns=? AND source=? AND key=?", ns, src, key)}
        names = refs | aliases
        idents = {f"{s}={v}" for s, v in keys}
        found: dict[int, object] = {}
        for sql, items in (("SELECT * FROM relation WHERE ns=? AND from_entity IN ({})", ids),
                           ("SELECT * FROM relation WHERE ns=? AND to_entity IN ({})", ids),
                           ("SELECT * FROM relation WHERE ns=? AND a IN ({})", names),
                           ("SELECT * FROM relation WHERE ns=? AND b IN ({})", names),
                           ("SELECT * FROM relation WHERE ns=? AND a_key IN ({})", idents),
                           ("SELECT * FROM relation WHERE ns=? AND b_key IN ({})", idents)):
            for r in self._in(sql, ns, items):
                found[r["id"]] = r
        if not found:
            return 0
        self._refs.pop(ns, None)
        moved = []
        for r in found.values():
            fa, fb = self._end(ns, r["a"]), self._end(ns, r["b"])
            if (fa, fb) != (r["from_entity"], r["to_entity"]):
                moved.append((fa, fb, r["id"]))
        if moved:
            self.db.executemany("UPDATE relation SET from_entity=?, to_entity=? WHERE id=?", moved)
            self._hier.pop(ns, None)
        return len(moved)

    def _end(self, ns: str, ref: str) -> str | None:
        """one relation end -> the live entity it names now, or None"""
        try:
            hits = self._lookup(ns, ref)
        except Invalid:
            return None
        return hits[0] if len(hits) == 1 else None

    def _similar_index(self, ns: str, scheme: str, th: float) -> engine.SimilarIndex:
        idx = self._similar.setdefault(ns, {}).get(scheme)
        if idx is None or idx.th != th:
            idx = engine.SimilarIndex((r["value"] for r in self.q("SELECT DISTINCT value FROM record_ident WHERE ns=? AND scheme=?", ns, scheme)), th)
            self._similar[ns][scheme] = idx
        return idx

    def _suggest_scope(self, ns: str, res: dict, recs: list, touched: set, keys: set, decisions, cause, now: float) -> None:
        """Bring the open suggestions up to date after a scoped resolve. A pair can only have changed if one side is
        an entity the resolve touched (its records, kind or unique values moved), so pairs between two other
        entities are kept, and every pair with a touched entity is worked out again, with the same rules as
        engine.suggestions: a shared suggest or similar value, or close similar values."""
        onto = self.ontology(ns)
        blocking = {s for s in onto.doc.get("identifiers") or {} if onto.scheme(s)["match"] in ("suggest", "similar")}
        unique = {s for s in onto.doc.get("identifiers") or {} if onto.scheme(s).get("unique")}
        for sch, v in keys:                               # keep the similar indexes in step with the values
            if onto.scheme(sch)["match"] == "similar" and ns in self._similar and sch in self._similar[ns]:
                idx = self._similar[ns][sch]
                if self.q("SELECT 1 FROM record_ident WHERE ns=? AND scheme=? AND value=? LIMIT 1", ns, sch, v):
                    idx.add(v)
                else:
                    idx.remove(v)
        ents = res["entities"]
        info: dict[str, dict] = {e: {"kind": x["kind"], "name": x["name"]} for e, x in ents.items()}
        uniq: dict[str, dict] = {}
        for r in recs:
            e = res["crosswalk"].get(r.ref)
            for sch, v in r.identifiers:
                if sch in unique:
                    uniq.setdefault(e, {}).setdefault(sch, set()).add(onto.normalize(sch, v))

        def about(e):
            if e not in info:
                row = self.q("SELECT kind, name FROM entity WHERE ns=? AND id=?", ns, e)
                info[e] = {"kind": row[0]["kind"] if row else "", "name": row[0]["name"] if row else ""}
                u: dict = {}
                if unique:
                    for x in self.q("SELECT i.scheme, i.value FROM record_ident i JOIN record r ON r.ns=i.ns AND "
                                    "r.source=i.source AND r.key=i.key WHERE i.ns=? AND r.entity=?", ns, e):
                        if x["scheme"] in unique:
                            u.setdefault(x["scheme"], set()).add(x["value"])
                uniq[e] = u
            return info[e]

        entity_of: dict[str, str | None] = dict(res["crosswalk"])

        def ent(ref):
            if ref not in entity_of:
                hits = self._lookup(ns, ref) if RECORD_REF.match(ref) else []
                entity_of[ref] = hits[0] if hits else None
            return entity_of[ref]
        apart = set()
        for a, b, same in decisions:
            if not same and (a in res["crosswalk"] or b in res["crosswalk"]):
                apart.add(frozenset((ent(a), ent(b))))

        def ok(a, b, sch):
            if a == b or frozenset((a, b)) in apart:
                return False
            ka, kb = about(a)["kind"], about(b)["kind"]
            if not (onto.scheme(sch).get("across_kinds") or engine.kinds_agree(ka, kb)):
                return False
            ua, ub = uniq.get(a, {}), uniq.get(b, {})
            return not any(s in ub and not v & ub[s] for s, v in ua.items())

        found: dict[frozenset, dict] = {}
        seen = set()

        def add(a, b, score, reason, why):
            k = frozenset((a, b))
            if (k, why) in seen:
                return
            seen.add((k, why))
            x = found.setdefault(k, {"a": min(a, b), "b": max(a, b), "score": 0.0, "reasons": []})
            x["score"] = max(x["score"], score)
            x["reasons"].append(reason)

        holders: dict = {}

        def held(sch, v):
            if (sch, v) not in holders:
                holders[(sch, v)] = self._ident_entities(ns, sch, v)
            return holders[(sch, v)]
        for r in sorted(recs, key=lambda r: r.seq):
            e = res["crosswalk"].get(r.ref)
            if e is None:
                continue
            for sch, v in r.identifiers:
                if sch not in blocking:
                    continue
                nv = onto.normalize(sch, v)
                if not nv:
                    continue
                for p in held(sch, nv):
                    if ok(e, p, sch):
                        add(e, p, 0.9, {"identifier": sch, "value": nv, "match": "same"}, (sch, nv))
                if onto.scheme(sch)["match"] == "similar":
                    th = float(onto.scheme(sch).get("threshold") or 0.88)
                    for y, ratio in self._similar_index(ns, sch, th).close_to(nv):
                        x1, y1 = min(nv, y), max(nv, y)
                        for p in held(sch, y):
                            if ok(e, p, sch):
                                add(e, p, round(0.6 + 0.3 * ratio, 3), {"identifier": sch, "value": [x1, y1], "match": "similar",
                                                                       "ratio": round(ratio, 3)}, (sch, x1, y1))
        new = sorted(found.values(), key=lambda s: (-s["score"], s["a"], s["b"]))
        current = self._suggest.get(ns)
        if current is None:
            current = [{k: v for k, v in json.loads(r["detail"]).items() if k not in ("a_name", "b_name")}
                       for r in self.q("SELECT detail FROM queue WHERE ns=?", ns)]
        kept = [x for x in current if x["a"] not in touched and x["b"] not in touched]
        self._suggest[ns] = sorted(kept + new, key=lambda s: (-s["score"], s["a"], s["b"]))[:QUEUE_MAX]
        for x in new:
            about(x["a"]), about(x["b"])
        self._sync_queue(ns, new, info, entity_of, decisions, cause, now, scope=touched)

    # ------------------------------------------------------------------ resolution
    @staticmethod
    def _as_records(rows) -> list[Record]:
        return [Record(source=r["source"], key=r["key"], kind=r["kind"] or "", name=r["name"] or "",
                       identifiers=[tuple(x) for x in json.loads(r["identifiers"])], attributes=json.loads(r["attributes"]),
                       observed_at=r["observed_at"] or "", seq=r["rowid"]) for r in rows]

    def _load_records(self, ns) -> list[Record]:
        return self._as_records(self.q("SELECT rowid, * FROM record WHERE ns=?", ns))

    def _decision_refs(self, ns: str, *refs) -> list[str]:
        """record refs as a decision holds them -> the refs they name now (following renamed keys)"""
        out = []
        for ref in refs:
            src, key = ref.split(":", 1)
            out.append(f"{src}:{self._canon_key(ns, src, key)}")
        return out

    def _current(self, ns: str) -> Callable[[str], str]:
        """a function from a record ref to the ref it has now, for decisions recorded before renames moved them"""
        aliases = {f"{r['source']}:{r['old_key']}": f"{r['source']}:{r['key']}"
                   for r in self.q("SELECT source, old_key, key FROM record_alias WHERE ns=?", ns)}

        def current(ref):
            seen = set()
            while ref in aliases and ref not in seen:
                seen.add(ref)
                ref = aliases[ref]
            return ref
        return current

    def _decisions(self, ns):
        """[(ref, ref, same)], with refs to a renamed key followed to the current one"""
        current = self._current(ns)
        return [(current(r["a"]), current(r["b"]), bool(r["same"]))
                for r in self.q("SELECT a, b, same FROM decision WHERE ns=? ORDER BY id", ns)]

    def _splits(self, ns: str) -> list[tuple[str, set]]:
        """[(record split off, the records it was split off)]"""
        rows = self.q("SELECT a, b, split FROM decision WHERE ns=? AND split IS NOT NULL ORDER BY id", ns)
        if not rows:
            return []
        current = self._current(ns)
        out: dict[int, tuple[str, set]] = {}
        for r in rows:
            out.setdefault(r["split"], (current(r["a"]), set()))[1].add(current(r["b"]))
        return list(out.values())

    def resolve(self, ns: str, _depth: int = 0, cause: dict | None = None, full: bool = False) -> dict:
        """re-resolve a namespace: -> counts and the id events it caused. cause says what led to it (a sync of one
        source, a decision): it's kept with each event.

        A resolve looks only at what the writes since the last one could have moved (see :meth:`_scope`): the
        records they touched and everything joined to those, through a shared exact identifier, an entity they
        belonged to or a "same" decision. Everything else can't have moved, so it isn't read. The whole namespace
        is resolved again with full=True, after the ontology changes, and with probabilistic scoring, whose model
        is fitted on every pair. What the writes touched is noted in the pending table with each write, so a restart
        loses none of it."""
        with self._tx():
            self.ensure_ns(ns)
            dirty, gone_ents = self._pending(ns)
            self._bring_back(ns, None if dirty is None else dirty["refs"])
            onto = self.ontology(ns)
            now = time.time()
            decisions = self._decisions(ns)
            if full or dirty is None or self.always_full or onto.scoring["model"] == "probabilistic":
                recs = self._load_records(ns)
                previous = {f"{r['source']}:{r['key']}": r["entity"]
                            for r in self.q("SELECT source, key, entity FROM record WHERE ns=? AND entity IS NOT NULL", ns)}
                history = {r["id"]: r["merged_into"] for r in self.q("SELECT id, merged_into FROM entity WHERE ns=?", ns)}
                overrides = {}
                for r in self.q("SELECT entity, field, value FROM override WHERE ns=?", ns):
                    overrides.setdefault(r["entity"], {})[r["field"]] = json.loads(r["value"])
                live_ids = [r["id"] for r in self.q("SELECT id FROM entity WHERE ns=? AND merged_into IS NULL AND retired=0", ns)]
                res = engine.resolve(recs, onto, decisions, previous, history, overrides, live_ids=live_ids,
                                     splits=self._splits(ns))
                changed = self._apply(ns, previous, res, gone_ents, cause, now)
                self.relink(ns, res["crosswalk"], recs)
                self.db.execute("DELETE FROM issue WHERE ns=?", (ns,))
                for i in res["issues"]:
                    self.db.execute("INSERT INTO issue (ns, detail) VALUES (?,?)", (ns, _j(i)))
                model: dict = {}
                self._suggest[ns] = engine.suggestions(recs, res["crosswalk"], onto, decisions, res["entities"],
                                                       limit=QUEUE_MAX, model_out=model)
                self._model[ns] = model
                self._similar.pop(ns, None)
                self._sync_queue(ns, self._suggest[ns], res["entities"], res["crosswalk"], decisions, cause, now)
                scope = None
            else:
                res, changed, scope = self._resolve_scope(ns, dirty, gone_ents, decisions, cause, now)
            self._refs.pop(ns, None)
            self.edits.repoint(ns)
            self.edits.follow_renames(ns)
            self._changed(ns)
        counts = {}
        for ev in res["events"]:
            counts[ev["type"]] = counts.get(ev["type"], 0) + 1
        if scope is None or ns not in self._live:
            self._live[ns] = self.q("SELECT count(*) c FROM entity WHERE ns=? AND merged_into IS NULL AND retired=0", ns)[0]["c"]
        else:
            self._live[ns] += scope.pop("live_change")
        out = {"entities": self._live[ns],
               "changed": changed, "events": counts, "issues": len(res["issues"]) if scope is None else
               self.q("SELECT count(*) c FROM issue WHERE ns=?", ns)[0]["c"]}
        if scope is not None:
            out["scope"] = scope
        joined = self._auto_join(ns, res) if _depth < 3 else 0
        if joined:
            again = self.resolve(ns, _depth + 1, cause={"what": "auto_join", "decisions": joined})
            again["auto_joined"] = joined + again.get("auto_joined", 0)
            again["changed"] += changed
            for k, n in counts.items():
                again["events"][k] = again["events"].get(k, 0) + n
            return again
        return out

    def _apply(self, ns: str, previous: dict, res: dict, gone_ents: dict, cause: dict | None, now: float) -> int:
        """write what the engine worked out: each record's entity, the entities' values, and the events. previous
        is the crosswalk the engine started from (every record, or the ones in scope). -> how many entities changed"""
        moved = [(eid, ns, *ref.split(":", 1)) for ref, eid in res["crosswalk"].items() if previous.get(ref) != eid]
        if moved:
            self.db.executemany("UPDATE record SET entity=? WHERE ns=? AND source=? AND key=?", moved)
        ids = set(res["entities"]) | {ev["id"] for ev in res["events"]} | {ev["into"] for ev in res["events"] if ev.get("into")}
        existing = {r["id"]: r for r in self._entity_rows(ns, sorted(ids))}
        self._returned(res, existing)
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
        gone_refs = {k: list(v) for k, v in gone_ents.items()}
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
        return changed

    @staticmethod
    def _returned(res: dict, existing: dict) -> None:
        """a retired entity whose records are back is minted again, under its own id: whoever follows the events was
        told that it was gone"""
        res["events"][:0] = [{"type": "mint", "id": eid, "returned": True} for eid in res["entities"]
                             if eid in existing and existing[eid]["retired"]]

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
        kept on records like anyone's, so they show in the list, hold through syncs, and can be undone. A join that
        would bring together what someone decided is different is left in the queue, for a person."""
        th = self.ontology(ns).scoring.get("auto_join")
        if not th:
            return 0
        first: dict = {}
        for ref, eid in sorted(res["crosswalk"].items()):
            first.setdefault(eid, ref)
        together = engine.Groups(first, [(res["crosswalk"][a], res["crosswalk"][b]) for a, b, same in self._decisions(ns)
                                         if not same and a in res["crosswalk"] and b in res["crosswalk"]])
        n = 0
        with self.lock:
            for sg in self._suggest.get(ns, []):
                if sg["score"] < th or sg["a"] not in first or sg["b"] not in first:
                    continue
                if together.union(sg["a"], sg["b"]):
                    continue
                why = f"match probability {sg['score']:.4f}: " + ", ".join(
                    f"{e['identifier']} {e['level']} ({e['weight']:+.1f})" for e in sg.get("evidence", []))
                self.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at) VALUES (?,?,?,?,?,?,?)",
                                (ns, first[sg["a"]], first[sg["b"]], 1, AUTO, why, time.time()))
                self._touch(ns, refs=[first[sg["a"]], first[sg["b"]]])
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
        onto, attributes = self.ontology(r["ns"]), json.loads(r["attributes"] or "{}")
        return {"id": r["id"], "kind": r["kind"], "class": onto.class_of(r["kind"]), "interfaces": onto.interfaces_of(r["kind"], attributes),
                "name": r["name"], "attributes": attributes,
                "sources": json.loads(r["sources"] or "[]"), "records": r["members"],
                "conflicts": sorted(json.loads(r["conflicts"] or "{}"))}

    def entities(self, ns: str, kind=None, q=None, source=None, limit=100, offset=0, cls=None, interface=None) -> dict:
        where, args = ["ns=?", "merged_into IS NULL", "retired=0"], [ns]
        if kind is not None:
            where.append("kind=?")
            args.append(kind)
        if cls is not None:
            if cls not in CLASSES:
                raise Invalid(f"class: one of {', '.join(CLASSES)}")
            kinds = self.ontology(ns).kinds_of(cls)
            where.append(f"kind IN ({','.join('?' * len(kinds))})")
            args += kinds
        if interface is not None:
            has, has_args = self._having(ns, interface)
            where.append(has)
            args += has_args
        for word in list(dict.fromkeys((q or "").split()))[:50]:  # each somewhere, in any order: "kitchen lights" is light.kitchen_lights too
            where.append("(name LIKE ? OR id = ? OR attributes LIKE ? OR id IN (SELECT entity FROM record WHERE ns=? AND (key LIKE ? OR name LIKE ? OR identifiers LIKE ?)))")
            like = f"%{word}%"
            args += [like, word, like, ns, like, like, like]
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
            gone = self.edits.why_gone(ns, self._merged_to(ns, eid) or eid)
            raise NotFound(f"entity {eid} was retired{gone or ': its records are gone'}" if r else f"no entity {eid}")
        r = self.q("SELECT * FROM entity WHERE ns=? AND id=?", ns, live)[0]
        e = self._entity_row(r)
        e["conflicts"] = json.loads(r["conflicts"] or "{}")
        if live != eid:
            e["requested"] = eid
        e["members"] = [self._record(x) for x in self.q("SELECT * FROM record WHERE ns=? AND entity=? ORDER BY rowid", ns, live)]
        e["overrides"] = self.edits.hand_set(ns, live)
        said = engine.statements(self._as_records(self.q("SELECT rowid, * FROM record WHERE ns=? AND entity=? ORDER BY rowid", ns, live)),
                                 self.ontology(ns))
        e["values"] = {k: {**({"source": HAND, **e["overrides"][k]} if k in e["overrides"] else said[k][0]), "said": said.get(k, [])}
                       for k in ["name", "kind", *sorted((set(said) | set(e["overrides"])) - {"name", "kind"})]
                       if k in said or k in e["overrides"]}
        e["taken_away"] = self.edits.taken_away(ns, live)
        e["former_ids"] = [x["id"] for x in self.q("SELECT id FROM entity WHERE ns=? AND merged_into=?", ns, live)]
        rels = self.relations(ns, entity=live, limit=relations_limit)
        e["relations"], e["relations_total"] = rels["relations"], rels["total"]
        e["signals"] = self._signals(ns, e)
        e["created"], e["updated"] = r["created"], r["updated"]
        return e

    # ------------------------------------------------------------------ interfaces
    @staticmethod
    def _where(where: dict, p: str = "") -> tuple[str, list]:
        """attributes that have one of the values named for each, itself or as {value, unit}, as SQL and its arguments"""
        sql, args = "", []
        for attr, values in where.items():
            one = (f"(coalesce(json_type({p}attributes, ?), '') NOT IN ('array', 'object')"
                   f" AND json_extract({p}attributes, ?) IN ({','.join('?' * len(values))}))")
            sql += f" AND ({one} OR {one})"
            for path in (f'$."{attr}"', f'$."{attr}".value'):
                args += [path, path, *values]
        return sql, args

    def _having(self, ns: str, interface: str) -> tuple[str, list]:
        """the entities that have an interface, as SQL and its arguments"""
        onto = self.ontology(ns)
        if interface not in onto.interfaces:
            raise Invalid(f"no interface {interface}" + (f" (there are: {', '.join(onto.interfaces)})" if onto.interfaces else ": the ontology declares none"))
        sql, args = [], []
        for kind, terms in onto.implementers(interface).items():
            also, also_args = self._where(terms["where"])
            sql.append(f"(kind=?{also})")
            args += [kind, *also_args]
        return f"({' OR '.join(sql) or '0'})", args

    def _given_by(self, ns: str, by: dict, more: str = "") -> tuple[str, list]:
        """the live things (g) that give a signal now, each to what its relation (r) goes to, as FROM and WHERE and its arguments"""
        where, args = ["r.ns=?", "r.type=?", "g.merged_into IS NULL", "g.retired=0"], [ns, by["relation"]]
        self._at(_now_iso(), where, args)
        also, also_args = self._where(by["where"], "g.")
        return f"FROM relation r JOIN entity g ON g.ns=r.ns AND g.id=r.from_entity WHERE {' AND '.join(where)}{also}{more}", args + also_args

    def _signals(self, ns: str, e: dict) -> dict:
        """which things give each signal of each interface a thing has: {interface: {signal: [{id, kind, name}]}}. The
        thing itself, unless its kind says a related one does (the first 100); none when no thing fits."""
        onto = self.ontology(ns)
        out: dict[str, dict] = {}
        for name in e["interfaces"]:
            terms = onto.implements[e["kind"]][name]["signals"]
            out[name] = {}
            for signal in onto.interfaces[name]["signals"]:
                if signal not in terms:
                    out[name][signal] = [{"id": e["id"], "kind": e["kind"], "name": e["name"]}]
                    continue
                sql, args = self._given_by(ns, terms[signal], " AND r.to_entity=?")
                out[name][signal] = [dict(r) for r in self.q(f"SELECT DISTINCT g.id id, g.kind kind, g.name name {sql} ORDER BY g.name, g.id LIMIT 100", *args, e["id"])]
        return out

    def interfaces(self, ns: str, limit=500) -> list[dict]:
        """each declared interface, with the kinds that implement it, how many things have it, and which of those have
        nothing to give one of its signals"""
        onto, out = self.ontology(ns), []
        for name, spec in onto.interfaces.items():
            has, has_args = self._having(ns, name)
            live = f"ns=? AND merged_into IS NULL AND retired=0 AND {has}"
            missing: list[dict] = []
            total = 0
            for kind, terms in onto.implementers(name).items():
                for signal, by in terms["signals"].items():
                    sql, args = self._given_by(ns, by, " AND r.to_entity IS NOT NULL")
                    lacks = f"FROM entity WHERE {live} AND kind=? AND id NOT IN (SELECT r.to_entity {sql})"
                    lacks_args = [ns, *has_args, kind, *args]
                    total += self.q(f"SELECT count(*) c {lacks}", *lacks_args)[0]["c"]
                    missing += [{"signal": signal, "entity": r["id"], "kind": kind, "name": r["name"]}
                                for r in self.q(f"SELECT id, name {lacks} ORDER BY name, id LIMIT ?", *lacks_args, max(0, limit - len(missing)))]
            out.append({"name": name, **spec, "kinds": onto.implementers(name),
                        "entities": self.q(f"SELECT count(*) c FROM entity WHERE {live}", ns, *has_args)[0]["c"],
                        "missing_total": total, "missing": missing})
        return out

    def set_overrides(self, ns: str, eid: str, fields: dict, by: str = "") -> dict:
        """values set by hand on one entity, kept as an edit like any other (None gives the sources' value back)"""
        self.edits.make(ns, [{"do": "set", "thing": eid, "fields": fields}], by=by)
        return self.entity(ns, eid)

    # ------------------------------------------------------------------ decisions and suggestions
    def decide(self, ns: str, a, b, same: bool, by="", why="", resolve=True) -> dict:
        """Record that two things are the same or different, in place of an earlier answer on the same two records.
        "Same" across a split takes it back between the things it joins: the record belongs with that one after all."""
        with self._deciding(ns):
            ra, rb = self._record_ref_for(ns, a), self._record_ref_for(ns, b)
            if ra == rb:
                raise Invalid("a decision needs two different things")
            pair = "ns=? AND ((a=? AND b=?) OR (a=? AND b=?))"
            if same:
                splits = self.q("SELECT * FROM decision WHERE ns=? AND split IS NOT NULL ORDER BY id", ns)
                one = self._joined_by(ns, ra, rb) if splits else set()
                self._lift(ns, [r for r in splits if one.issuperset(self._decision_refs(ns, r["a"], r["b"]))] +
                           self.q(f"SELECT * FROM decision WHERE {pair} AND split IS NULL AND same=0", ns, ra, rb, rb, ra))
                kept = None
            else:                                     # a later answer than any "same" on this pair that was set aside
                current = self._current(ns)
                self._set_aside(ns, lambda d: None if {current(d["a"]), current(d["b"])} == {ra, rb} else d)
                was = self.q(f"SELECT replaced FROM decision WHERE {pair} AND split IS NULL AND replaced IS NOT NULL", ns, ra, rb, rb, ra)
                kept = _j([d for r in was for d in json.loads(r["replaced"])]) if was else None
            self.db.execute(f"DELETE FROM decision WHERE {pair} AND split IS NULL", (ns, ra, rb, rb, ra))
            cur = self.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at, replaced) VALUES (?,?,?,?,?,?,?,?)",
                                  (ns, ra, rb, int(bool(same)), by, why, time.time(), kept))
            self._touch(ns, refs=[ra, rb])
            out = {"id": cur.lastrowid, "a": ra, "b": rb, "same": bool(same)}
            if resolve:
                out["resolve"] = self.resolve(ns, cause={"what": "decision", "decision": cur.lastrowid, "same": bool(same), "by": by})
                out["entity"] = self.resolve_one(ns, ra) if same else None
        return out

    def _joined_by(self, ns: str, ra: str, rb: str) -> set[str]:
        """every record that "ra and rb are the same" makes one thing: each one's whole thing, what "same" decisions tie
        to any of those (not resolved yet, too), and so on"""
        ties: dict[str, set] = {}
        for a, b in self._ties(ns):
            ties.setdefault(a, set()).add(b)
            ties.setdefault(b, set()).add(a)
        out: set[str] = set()
        ents: set[str] = set()
        todo = {ra, rb}
        while todo:
            ref = todo.pop()
            out.add(ref)
            todo |= ties.get(ref, set()) - out
            for r in self.q("SELECT entity FROM record WHERE ns=? AND source=? AND key=? AND entity IS NOT NULL", ns, *ref.split(":", 1)):
                if r["entity"] not in ents:
                    ents.add(r["entity"])
                    todo |= {f"{m['source']}:{m['key']}" for m in
                             self.q("SELECT source, key FROM record WHERE ns=? AND entity=?", ns, r["entity"])} - out
        return out

    def decide_many(self, ns: str, decisions: list, by="", why="") -> dict:
        """Several decisions, then one resolve (a resolve per answer is slow on a big namespace). Each is {a, b,
        same, by?, why?}; by and why fill in where one doesn't say. -> the ids recorded and the resolve."""
        if not isinstance(decisions, list) or not decisions:
            raise Invalid("decisions: a list of {a, b, same}")
        ids = []
        with self._deciding(ns):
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

    def split(self, ns: str, entity, record, by="", why="") -> dict:
        """Split one record off its thing: "different" from each of the others, kept as one split that one undo takes
        back. A "same" decision between it and one of them is set aside, and comes back with the undo.
        -> its id, the record, the entity the record is now, and the rest's (more than one when only the record held
        them together)"""
        if not RECORD_REF.match(ref_string(record)):
            raise Invalid(f"record {record!r}: one of the entity's records, as source:key")
        with self._deciding(ns):
            hits = self.lookup(ns, entity)
            if len(hits) != 1:
                raise NotFound(f"{entity} names {'no entity' if not hits else 'more than one entity'}")
            ref = self._record_ref_for(ns, record)
            members = [f"{r['source']}:{r['key']}" for r in
                       self.q("SELECT source, key FROM record WHERE ns=? AND entity=? ORDER BY rowid", ns, hits[0])]
            if ref not in members:
                raise Invalid(f"{ref} isn't one of {hits[0]}'s records: {', '.join(members)}")
            rest = [m for m in members if m != ref]
            if not rest:
                raise Invalid(f"{hits[0]} has only one record: there's nothing to split it from")
            current = self._current(ns)
            replaced: dict[str, list] = {}
            for r in self.q("SELECT * FROM decision WHERE ns=? AND same=1 ORDER BY id", ns):
                a, b = current(r["a"]), current(r["b"])
                other = b if a == ref else a if b == ref else None
                if other in rest:
                    replaced.setdefault(other, []).append({"a": a, "b": b, "by": r["by"], "why": r["why"], "at": r["at"]})
                    self.db.execute("DELETE FROM decision WHERE id=?", (r["id"],))
            sid, now = None, time.time()
            for m in rest:
                cur = self.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at) VALUES (?,?,?,?,?,?,?)", (ns, ref, m, 0, by, why, now))
                sid = sid or cur.lastrowid
                held = [{**d, "aside": sid} for d in replaced.get(m, ())]
                self.db.execute("UPDATE decision SET split=?, replaced=? WHERE id=?", (sid, _j(held) if held else None, cur.lastrowid))
            self._touch(ns, refs=members)
            res = self.resolve(ns, cause={"what": "split", "decision": sid, "record": ref, "by": by})
            return {"id": sid, "record": ref, "entity": self.resolve_one(ns, ref),
                    "rest": list(dict.fromkeys(self.resolve_one(ns, m) for m in rest)), "resolve": res}

    def _lift(self, ns: str, rows: list) -> None:
        """take "different" decisions back, and give back the "same" ones they set aside. One that would bring together
        what a later "different" still keeps apart is set aside by that one instead"""
        self.db.executemany("DELETE FROM decision WHERE id=?", [(r["id"],) for r in rows])
        self._touch(ns, refs=sorted(set(self._decision_refs(ns, *(x for r in rows for x in (r["a"], r["b"]))))))
        held = [d for r in rows for d in json.loads(r["replaced"] or "[]")]
        if not held:
            return
        current = self._current(ns)
        ties = self._ties(ns)
        different = [(r["id"], current(r["a"]), current(r["b"])) for r in
                     self.q("SELECT id, a, b FROM decision WHERE ns=? AND same=0 ORDER BY id", ns)]
        here = self._present(ns, (current(d[k]) for d in held for k in ("a", "b")))
        refs = {x for t in ties for x in t} | {x for _, *pair in different for x in pair} | here
        since: dict[int, engine.Groups] = {}          # when a "same" was set aside -> who is one, and kept apart since
        for d in held:
            a, b, aside = current(d["a"]), current(d["b"]), d["aside"]
            if {a, b} <= here:
                if aside not in since:
                    since[aside] = engine.Groups(refs, [(x, y) for i, x, y in different if i > aside])
                    for x, y in ties:
                        since[aside].union(x, y, force=True)
                pair = since[aside].apart_pair(a, b)
                if pair:
                    did = next(i for i, x, y in different if i > aside and {x, y} == set(pair))
                    kept = json.loads(self.q("SELECT replaced FROM decision WHERE id=?", did)[0]["replaced"] or "[]")
                    self.db.execute("UPDATE decision SET replaced=? WHERE id=?", (_j([*kept, d]), did))
                    continue
                ties.append((a, b))
                for together in since.values():
                    together.union(a, b, force=True)
            self.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at) VALUES (?,?,?,?,?,?,?)",
                            (ns, a, b, 1, d["by"], d["why"], d["at"]))
            self._touch(ns, refs=[a, b])

    def _present(self, ns: str, refs: Iterable[str]) -> set[str]:
        """the refs that name a record now: a decision outlives its records"""
        return {ref for ref in set(refs) if self.q("SELECT 1 FROM record WHERE ns=? AND source=? AND key=?", ns, *ref.split(":", 1))}

    def _ties(self, ns: str) -> list[tuple[str, str]]:
        """the "same" decisions that hold now, both of their records being there"""
        same = [(a, b) for a, b, ok in self._decisions(ns) if ok]
        here = self._present(ns, (x for pair in same for x in pair))
        return [(a, b) for a, b in same if a in here and b in here]

    def _set_aside(self, ns: str, change: Callable[[dict], dict | None]) -> None:
        """rewrite each "same" decision that a "different" one has set aside (None drops it)"""
        for r in self.q("SELECT id, replaced FROM decision WHERE ns=? AND replaced IS NOT NULL", ns):
            was = json.loads(r["replaced"])
            now = [d for d in map(change, was) if d is not None]
            if now != was:
                self.db.execute("UPDATE decision SET replaced=? WHERE id=?", (_j(now) if now else None, r["id"]))

    def decisions(self, ns: str) -> list[dict]:
        """every decision, oldest first. split: the id of the split it is part of, or None"""
        return [{"id": r["id"], "a": r["a"], "b": r["b"], "same": bool(r["same"]), "by": r["by"], "why": r["why"], "at": r["at"],
                 "split": r["split"], "a_entity": self.resolve_one(ns, r["a"]), "b_entity": self.resolve_one(ns, r["b"])}
                for r in self.q("SELECT * FROM decision WHERE ns=? ORDER BY id", ns)]

    def undecide(self, ns: str, did: int, resolve=True) -> dict:
        """Remove a decision. One that is part of a split takes the whole split back. Undoing an automatic join
        (scoring.auto_join) records "different" in its place, or the next resolve would make the same join again."""
        with self._deciding(ns):
            # a split's id still names it when its first decision is gone (an earlier version undoes them one by one)
            row = self.q("SELECT * FROM decision WHERE ns=? AND (id=? OR split=?) ORDER BY id LIMIT 1", ns, did, did)
            if not row:
                raise NotFound(f"no decision {did}")
            if row[0]["split"] is not None:
                rows = self.q("SELECT * FROM decision WHERE ns=? AND split=? ORDER BY id", ns, row[0]["split"])
                self._lift(ns, rows)
                return {"removed": len(rows), "split": row[0]["split"],
                        **({"resolve": self.resolve(ns, cause={"what": "undo", "decision": row[0]["split"]})} if resolve else {})}
            self._lift(ns, row)
            out = {"removed": 1}
            if row[0]["by"] == AUTO and row[0]["same"]:
                cur = self.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at) VALUES (?,?,?,?,?,?,?)",
                                      (ns, row[0]["a"], row[0]["b"], 0, AUTO + " undone", f"decision {did} undone", time.time()))
                out["replaced_by"] = cur.lastrowid
            return {**out, **({"resolve": self.resolve(ns, cause={"what": "undo", "decision": did})} if resolve else {})}

    def _open(self, ns: str) -> list[dict]:
        """the open suggestions, from the last resolve (or the queue table, after a restart)"""
        if ns not in self._suggest:
            rows = self.q("SELECT detail FROM queue WHERE ns=?", ns)
            if rows:
                self._suggest[ns] = sorted(({k: v for k, v in json.loads(r["detail"]).items() if k not in ("a_name", "b_name")}
                                            for r in rows), key=lambda s: (-s["score"], s["a"], s["b"]))
            else:
                self.resolve(ns)
        return self._suggest.get(ns, [])

    def suggestions(self, ns: str, limit=100) -> list[dict]:
        return [{k: v for k, v in s.items() if k not in ("since", "key", "band", "a_records", "b_records", "degree")}
                for s in self._described(ns)[:limit]]

    def _described(self, ns: str) -> list[dict]:
        """every open suggestion with both sides' kind, name, sources and size, and when it opened"""
        if ns in self._queue:
            return self._queue[ns]
        sugs = self._open(ns)
        ids = sorted({x for s in sugs for x in (s["a"], s["b"])})
        ents = {r["id"]: r for r in self._entity_rows(ns, ids)}
        degree: dict[str, int] = {}
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            for side in ("from_entity", "to_entity"):
                for r in self.q(f"SELECT {side} e, count(*) c FROM relation WHERE ns=? AND {side} IN ({','.join('?' * len(chunk))}) GROUP BY 1",
                                ns, *chunk):
                    degree[r["e"]] = degree.get(r["e"], 0) + r["c"]
        since = {(r["a"], r["b"]): r["since"] for r in self.q("SELECT a, b, since FROM queue WHERE ns=?", ns)}
        out = []
        for s in sugs:
            a, b = ents.get(s["a"]), ents.get(s["b"])
            if not (a and b):
                continue
            out.append({**s, "a_name": a["name"], "b_name": b["name"], "a_kind": a["kind"], "b_kind": b["kind"],
                        "a_sources": json.loads(a["sources"] or "[]"), "b_sources": json.loads(b["sources"] or "[]"),
                        "a_records": a["members"], "b_records": b["members"],
                        "degree": a["members"] + b["members"] + degree.get(s["a"], 0) + degree.get(s["b"], 0),
                        "key": f"{s['a']}|{s['b']}", "band": band(s["score"]), "since": since.get((s["a"], s["b"]))})
        self._queue[ns] = out
        return out

    def _sync_queue(self, ns: str, sugs: list, ents: dict, crosswalk: dict, decisions, cause: dict | None, now: float,
                    scope: set | None = None) -> None:
        """keep the queue table in step with the suggestions, and note each pair that opened or closed (and why)
        in the change feed, for a work system that follows it. ents: {id: {kind, name}} for each side. With scope,
        only pairs with a side in it are compared (sugs then holds just those)."""
        self._queue.pop(ns, None)
        if scope is None:
            rows = self.q("SELECT a, b, score, kind, since, detail FROM queue WHERE ns=?", ns)
        else:
            rows = {(r["a"], r["b"]): r for sql in ("SELECT a, b, score, kind, since, detail FROM queue WHERE ns=? AND a IN ({})",
                                                    "SELECT a, b, score, kind, since, detail FROM queue WHERE ns=? AND b IN ({})")
                    for r in self._in(sql, ns, scope)}.values()
        old = {(r["a"], r["b"]): r for r in rows}
        new = {(x["a"], x["b"]): x for x in sugs}
        apart = {frozenset((crosswalk.get(a), crosswalk.get(b))) for a, b, same in decisions if not same}
        changes, closed, opened, kept = [], [], [], []

        def kind(x):
            return (ents.get(x["a"]) or {}).get("kind") or (ents.get(x["b"]) or {}).get("kind") or ""

        def names(a, b):
            return {"a_name": (ents.get(a) or {}).get("name", ""), "b_name": (ents.get(b) or {}).get("name", "")}

        for k, x in new.items():
            stored = _j({**x, **names(*k)})        # the names too, so a close can say what the pair was
            if k in old:
                kept.append((x["score"], kind(x), stored, ns, *k))
                continue
            opened.append((ns, *k, x["score"], kind(x), now, stored))
            changes.append((ns, now, "open", *k, x["score"], _j({"kind": kind(x), **names(*k), "band": band(x["score"]),
                                                                 "identifiers": sorted({r["identifier"] for r in x.get("reasons") or []})})))
        for k, r in old.items():
            if k in new:
                continue
            a, b = (self.follow(ns, x) for x in k)
            why = ("joined" if a and a == b else "kept_apart" if a and b and frozenset((a, b)) in apart else
                   "changed" if not (a and b) or (a, b) != k and (b, a) != k else "no_longer_suggested")
            closed.append((ns, *k))
            d = json.loads(r["detail"])
            changes.append((ns, now, "close", *k, r["score"], _j({"kind": r["kind"], "a_name": d.get("a_name") or names(*k)["a_name"],
                                                                  "b_name": d.get("b_name") or names(*k)["b_name"], "reason": why,
                                                                  **({"now": [x for x in (a, b) if x]} if why == "changed" else {}),
                                                                  **({"cause": cause} if cause else {})})))
        if closed:
            self.db.executemany("DELETE FROM queue WHERE ns=? AND a=? AND b=?", closed)
        if opened:
            self.db.executemany("INSERT INTO queue (ns, a, b, score, kind, since, detail) VALUES (?,?,?,?,?,?,?)", opened)
        if kept:
            self.db.executemany("UPDATE queue SET score=?, kind=?, detail=? WHERE ns=? AND a=? AND b=?", kept)
        if changes:
            self.db.executemany("INSERT INTO queue_change (ns, at, change, a, b, score, detail) VALUES (?,?,?,?,?,?,?)", changes)

    def queue(self, ns: str, kind: str | None = None, source: str | None = None, identifier: str | None = None,
              match: str | None = None, band: str | None = None, min_score: float | None = None,
              max_score: float | None = None, sort: str = "score", limit: int = 50, offset: int = 0) -> dict:
        """The review queue: open suggestions, filtered and in priority order, a page at a time, with how many
        there are in each slice (each facet counted with the other filters on).

        kind: either side is this kind (a side with no kind, such as a mention, counts too). source: either side
        has a record from it. identifier, match (same or similar): the evidence. band: high, medium or low.
        sort: score (surest first), uncertain (nearest an even chance first), impact (the most records and
        relations at stake first) or oldest (longest open first).

        Who works the queue, by when, and who is told is a work system's business: it reads this, or follows
        :meth:`queue_changes`."""
        if sort not in QUEUE_SORTS:
            raise Invalid(f"sort: one of {', '.join(QUEUE_SORTS)}")
        if band is not None and band not in {b for b, _ in BANDS}:
            raise Invalid(f"band: one of {', '.join(b for b, _ in BANDS)}")
        if match is not None and match not in ("same", "similar"):
            raise Invalid("match: same or similar")
        items = self._described(ns)
        tests = {
            "kind": (lambda s: kind in (s["a_kind"], s["b_kind"]) and {s["a_kind"], s["b_kind"]} <= {kind, ""}) if kind is not None else None,
            "source": (lambda s: source in s["a_sources"] or source in s["b_sources"]) if source else None,
            "identifier": (lambda s: any(r.get("identifier") == identifier for r in s.get("reasons") or [])) if identifier else None,
            "band": (lambda s: s["band"] == band) if band else None,
            "match": (lambda s: any(r.get("match") == match for r in s.get("reasons") or [])) if match else None,
            "score": (lambda s: (min_score is None or s["score"] >= min_score) and (max_score is None or s["score"] <= max_score))
            if min_score is not None or max_score is not None else None,
        }

        def keep(s, but=None):
            return all(t(s) for k, t in tests.items() if t and k != but)
        facets: dict[str, dict] = {"kind": {}, "source": {}, "identifier": {}, "band": {}}
        for s in items:
            for dim in facets:
                if not keep(s, dim):
                    continue
                if dim == "kind":
                    vals = {s["a_kind"], s["b_kind"]} - {""} or {""}
                elif dim == "source":
                    vals = set(s["a_sources"]) | set(s["b_sources"])
                elif dim == "identifier":
                    vals = {r.get("identifier") for r in s.get("reasons") or []}
                else:
                    vals = {s["band"]}
                for v in vals:
                    facets[dim][v] = facets[dim].get(v, 0) + 1
        hits = [s for s in items if keep(s)]
        key = {"score": lambda s: (-s["score"], s["key"]), "uncertain": lambda s: (abs(s["score"] - 0.5), -s["score"], s["key"]),
               "impact": lambda s: (-s["degree"], -s["score"], s["key"]), "oldest": lambda s: (s["since"] or 0, -s["score"], s["key"])}[sort]
        hits.sort(key=key)
        return {"total": len(hits), "open": len(items), "sort": sort,
                "facets": {d: dict(sorted(v.items(), key=lambda kv: (-kv[1], str(kv[0])))) for d, v in facets.items()},
                "items": hits[offset:offset + limit] if limit else []}

    def queue_changes(self, ns: str, since: int = 0, limit: int = 500) -> list[dict]:
        """pairs that opened or closed in the queue, oldest first: what a work system follows to keep its own
        tasks in step (close says why: joined, kept_apart, changed or no_longer_suggested)"""
        return [{"seq": r["seq"], "at": r["at"], "change": r["change"], "a": r["a"], "b": r["b"], "key": f"{r['a']}|{r['b']}",
                 "score": r["score"], **json.loads(r["detail"] or "{}")}
                for r in self.q("SELECT * FROM queue_change WHERE ns=? AND seq>? ORDER BY seq LIMIT ?", ns, since, limit)]

    def issues(self, ns: str, decided=False, types: list | None = None) -> list[dict]:
        """refused joins, relation ends that name nothing and broken hierarchy rules. A refusal a "different"
        decision explains is the decision working, not something to look at: it's left out unless decided=True.
        types: only these (refused, dangling, hierarchy)."""
        if types:
            return [i for i in self.issues(ns, decided) if i.get("type") in types]
        out = [d for d in (json.loads(r["detail"]) for r in self.q("SELECT detail FROM issue WHERE ns=?", ns))
               if decided or not d.get("decided")]
        dangling = self.q("SELECT id, type, a, b, from_entity, to_entity FROM relation WHERE ns=? AND (from_entity IS NULL OR to_entity IS NULL) "
                          "ORDER BY id LIMIT ?", ns, -1 if self.edits.any_aside(ns) else 500)
        unexplained = self.edits.unexplained(ns)
        out += [{"type": "dangling", "relation": r["id"], "rel_type": r["type"], "ref": ref}
                for r in dangling if (ref := unexplained(r))][:500]
        out += self.hierarchy_issues(ns)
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
                rows.append((src, rkey, rtype, a, b, _j(attrs), _as_text("valid_from", r.get("valid_from")), _as_text("valid_to", r.get("valid_to")), conf))
            except Invalid as e:
                errs.append(f"relations[{i}]: {e}")
        if errs:
            raise Invalid("; ".join(errs[:50]))
        return rows

    def _relation_changes(self, ns: str, rows: list[tuple], source: str | None, replace: bool, renamed: dict[str, str] | None = None) -> history.Changes:
        """what writing these relations would change, next to what the sources said last, whatever a person corrected since.
        renamed: records that have another key in the same load, for a dry run, which doesn't store that"""
        existing = {(r["source"], r["rkey"]): tuple(r)[2:] for r in self.q(
            "SELECT source, rkey, type, a, b, attributes, valid_from, valid_to, confidence FROM relation WHERE ns=?", ns)}
        for key, fix in self.edits.corrections(ns).items():
            existing.pop(key, None)
            if fix["said"]:
                existing[key] = tuple(fix["said"])
        def now_named(ref: str) -> str:
            return current((renamed or {}).get(ref, ref))
        current = self._current(ns)
        return history.changes(rows, existing, source, replace, self._onto_or_empty(ns).history_types(), now_named, datetime.now(UTC))

    def _end_relation(self, ns: str, source: str, key: str, end: str, now: float) -> None:
        """end a relation and keep it under a key of its own, so that its source can send the same one again. What a person
        corrected on it goes with it"""
        new = self._set_beside(ns, source, key, end)
        fix = self.edits.corrections(ns, source, new).get((source, new))
        if fix and fix["said"]:
            self.edits.said(ns, source, new, (*fix["said"][:5], end, *fix["said"][6:]))
        else:
            self.db.execute("UPDATE relation SET valid_to=?, updated=? WHERE ns=? AND source=? AND rkey=?", (end, now, ns, source, new))

    def _set_beside(self, ns: str, source: str, key: str, mark: str) -> str:
        """free a relation's key for another -> the one it has now"""
        new = base = f"{key}#{mark}"
        n = 1
        while any(self.q(f"SELECT 1 FROM {t} WHERE ns=? AND source=? AND rkey=?", ns, source, new) for t in ("relation", "correction")):
            n += 1
            new = f"{base}#{n}"
        self._rekey_relation(ns, source, key, new)
        return new

    def _rekey_relation(self, ns: str, source: str, key: str, new: str) -> None:
        """give a relation another key, and what a person said of it with it"""
        for table in ("relation", "correction"):
            self.db.execute(f"UPDATE {table} SET rkey=? WHERE ns=? AND source=? AND rkey=?", (new, ns, source, key))
        self.edits.renamed(ns, "correction", {(source, key): new})

    def _write_relation(self, ns: str, row: tuple, now: float, by: str | None = None) -> None:
        self.db.execute("INSERT INTO relation (ns, source, rkey, type, a, b, attributes, valid_from, valid_to, confidence, updated, by) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT (ns, source, rkey) DO UPDATE SET type=excluded.type, a=excluded.a, "
                        "b=excluded.b, attributes=excluded.attributes, valid_from=excluded.valid_from, valid_to=excluded.valid_to, "
                        "confidence=excluded.confidence, updated=excluded.updated, by=excluded.by", (ns, *row, now, by))

    def put_relations(self, ns: str, relations: list, source: str | None = None, replace=False) -> dict:
        """Upsert relations. replace=True (with source) makes this the full set for that source. -> what changed:
        added, updated, unchanged and removed, and ended when a type that keeps its history lost any (and written: every
        relation in the batch, for older clients)"""
        if replace and not source:
            raise Invalid("replace needs a source: it removes that source's relations that aren't in the batch")
        if replace and source == HAND:
            raise Invalid(f"{HAND} is what people added here: a load can't replace it")
        rows = self._parse_relations(ns, relations, source)
        now = time.time()
        with self._tx():
            self.ensure_ns(ns)
            todo = self._relation_changes(ns, rows, source, replace)
            counts, write, gone = todo.counts, todo.write, todo.gone
            for src, key, end in todo.ended:
                self._end_relation(ns, src, key, end, now)
            gone += [(src, self._set_beside(ns, src, key, "moved")) for src, key in todo.displaced]
            for i, (src, key, _) in enumerate(todo.moved):       # by way of a key none has: rows can swap keys
                self._rekey_relation(ns, src, key, f"\0{i}")
            for i, (src, _, new) in enumerate(todo.moved):
                self._rekey_relation(ns, src, f"\0{i}", new)
            fixes = self.edits.corrections(ns)
            for row in write:
                fix = fixes.get((row[0], row[1]))
                if fix is None:
                    self._write_relation(ns, row, now)
                else:                                     # a person corrected it: that holds, over what the source says now
                    self.edits.said(ns, row[0], row[1], row[2:])
            for src, key in gone:
                self.db.execute("DELETE FROM relation WHERE ns=? AND source=? AND rkey=?", (ns, src, key))
                if (src, key) in fixes:
                    self.edits.said(ns, src, key, None)
            if len(write) > 2000:                         # a big batch: map every end at once
                self.relink(ns)
            elif write:
                self._link_rows(ns, [r["id"] for row in write for r in
                                     self.q("SELECT id FROM relation WHERE ns=? AND source=? AND rkey=?", ns, row[0], row[1])])
            if fixes:
                self.edits.follow_renames(ns)
            self._synced(ns, sorted({r[0] for r in rows} | ({source} if source else set())), "relations", counts, now)
        if write or gone or todo.ended:
            self._refs.pop(ns, None)
            self._hier.pop(ns, None)
        return {**counts, "written": len(rows)}

    def delete_relation(self, ns: str, rid: int) -> dict:
        row = self.q("SELECT source, rkey FROM relation WHERE ns=? AND id=?", ns, rid)
        if not row:
            raise NotFound(f"no relation {rid}")
        with self._tx():
            self.db.execute("DELETE FROM relation WHERE id=?", (rid,))
            self.db.execute("UPDATE correction SET said=NULL WHERE ns=? AND source=? AND rkey=?", (ns, *tuple(row[0])))
        self._hier.pop(ns, None)
        return {"removed": 1}

    # ------------------------------------------------------------------ relation ends
    def relink(self, ns: str, crosswalk: dict | None = None, records: list[Record] | None = None) -> int:
        """Work out every relation's ends as live entity ids and store the ones that moved, so reads, neighbors and
        trees query them through an index instead of mapping each end on every read. Resolve calls it with what it
        already holds (the crosswalk and the records); with neither it reads them. -> how many relations changed."""
        rows = self.q("SELECT id, a, b, from_entity, to_entity, a_key, b_key FROM relation WHERE ns=?", ns)
        if not rows:
            return 0
        onto = self.ontology(ns)
        rekeyed = [(ka, kb, r["id"]) for r in rows for ka, kb in [(self._ref_key(onto, r["a"]), self._ref_key(onto, r["b"]))]
                   if (ka, kb) != (r["a_key"], r["b_key"])]
        if rekeyed:
            self.db.executemany("UPDATE relation SET a_key=?, b_key=? WHERE id=?", rekeyed)
        if crosswalk is None:
            crosswalk = {f"{r['source']}:{r['key']}": r["entity"]
                         for r in self.q("SELECT source, key, entity FROM record WHERE ns=? AND entity IS NOT NULL", ns)}
        aliases = {(r["source"], r["old_key"]): r["key"] for r in self.q("SELECT source, old_key, key FROM record_alias WHERE ns=?", ns)}
        fwd = {r["id"]: (r["merged_into"], r["retired"]) for r in self.q("SELECT id, merged_into, retired FROM entity WHERE ns=?", ns)}
        onto = self.ontology(ns)
        schemes = set()
        for r in rows:
            for ref in (r["a"], r["b"]):
                if not ENTITY_ID.match(ref) and not RECORD_REF.match(ref):
                    m = IDENT_REF.match(ref)
                    if m:
                        schemes.add(m.group(1))
        idx: dict = {}
        if schemes:
            if records is None:
                records = [Record(source=r["source"], key=r["key"], identifiers=json.loads(r["identifiers"]))
                           for r in self.q("SELECT source, key, identifiers FROM record WHERE ns=?", ns)]
            for rec in records:
                eid = crosswalk.get(rec.ref)
                if eid:
                    for sch, v in rec.identifiers:
                        if sch in schemes:
                            idx.setdefault((sch, onto.normalize(sch, v)), set()).add(eid)

        def follow(eid):
            seen = set()
            while eid in fwd and eid not in seen:
                seen.add(eid)
                into, retired = fwd[eid]
                if into:
                    eid = into
                    continue
                return None if retired else eid
            return None

        memo: dict = {}

        def end(ref):
            if ref in memo:
                return memo[ref]
            out = None
            if ENTITY_ID.match(ref):
                out = follow(ref)
            else:
                m = RECORD_REF.match(ref)
                if m:
                    src, key = m.group(1), m.group(2)
                    out = crosswalk.get(f"{src}:{aliases.get((src, key), key)}")
                else:
                    m = IDENT_REF.match(ref)
                    if m:
                        hits = idx.get((m.group(1), onto.normalize(m.group(1), m.group(2))), ())
                        out = next(iter(hits)) if len(hits) == 1 else None
            memo[ref] = out
            return out

        moved = [(fa, fb, r["id"]) for r in rows
                 for fa, fb in [(end(r["a"]), end(r["b"]))] if (fa, fb) != (r["from_entity"], r["to_entity"])]
        if moved:
            self.db.executemany("UPDATE relation SET from_entity=?, to_entity=? WHERE id=?", moved)
            self._hier.pop(ns, None)
        return len(moved)

    def _link_rows(self, ns: str, ids: list[int]) -> None:
        """store the ends of a few relations just written, looking each end up"""
        def one(ref):
            try:
                return self.resolve_one(ns, ref)
            except Invalid:
                return None
        onto = self.ontology(ns)
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            rows = self.q(f"SELECT id, a, b FROM relation WHERE id IN ({','.join('?' * len(chunk))})", *chunk)
            self.db.executemany("UPDATE relation SET from_entity=?, to_entity=?, a_key=?, b_key=? WHERE id=?",
                                [(one(r["a"]), one(r["b"]), self._ref_key(onto, r["a"]), self._ref_key(onto, r["b"]), r["id"]) for r in rows])

    # ------------------------------------------------------------------ relations
    REL_SELECT = ("SELECT r.*, ea.kind fk, ea.name fn, eb.kind tk, eb.name tn FROM relation r "
                  "LEFT JOIN entity ea ON ea.ns=r.ns AND ea.id=r.from_entity "
                  "LEFT JOIN entity eb ON eb.ns=r.ns AND eb.id=r.to_entity")

    @staticmethod
    def _rel(r) -> dict:
        return {"id": r["id"], "source": r["source"], "key": r["rkey"], "type": r["type"], "from": r["a"], "to": r["b"],
                "from_entity": r["from_entity"], "to_entity": r["to_entity"], "from_kind": r["fk"] or "",
                "to_kind": r["tk"] or "", "from_name": r["fn"] or "", "to_name": r["tn"] or "",
                "attributes": json.loads(r["attributes"] or "{}"), "valid_from": r["valid_from"], "valid_to": r["valid_to"],
                "confidence": r["confidence"], **({"by": r["by"], "at": r["updated"]} if r["source"] == HAND else {})}

    @staticmethod
    def _at(at: str | None, where: list, args: list, p: str = "r.") -> None:
        """only relations valid at a time: those that started by then and hadn't ended"""
        if at:
            where.append(f"(coalesce({p}valid_from, '') = '' OR {p}valid_from <= ?) AND (coalesce({p}valid_to, '') = '' OR {p}valid_to > ?)")
            args += [at, at]

    def relations(self, ns: str, entity: str | None = None, rtype: str | None = None, at: str | None = None,
                  limit=1000, offset=0) -> dict:
        """relations with both ends mapped to entities. entity: only those touching it. at: only those valid then."""
        where, args = ["r.ns=?"], [ns]
        if rtype:
            where.append("r.type=?")
            args.append(rtype)
        if entity:
            where.append("r.id IN (SELECT id FROM relation WHERE ns=? AND from_entity=? UNION "
                         "SELECT id FROM relation WHERE ns=? AND to_entity=?)")
            args += [ns, entity, ns, entity]
        self._at(at, where, args)
        w = " AND ".join(where)
        total = self.q(f"SELECT count(*) c FROM relation r WHERE {w}", *args)[0]["c"]
        if not limit:
            return {"total": total, "relations": []}
        rows = self.q(f"{self.REL_SELECT} WHERE {w} ORDER BY r.id LIMIT ? OFFSET ?", *args, limit, offset)
        return {"total": total, "relations": self.edits.mark(ns, [self._rel(r) for r in rows])}

    def _touching(self, ns: str, ids: list[str], direction: str, rtypes=None, at=None, cap=None) -> list[dict]:
        """the relations with a mapped end in ids, both ends mapped, through the index"""
        out: list[dict] = []
        sides = [s for s, ok in (("from_entity", direction in ("both", "out")), ("to_entity", direction in ("both", "in"))) if ok]
        seen = set()
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            for side in sides:
                other = "to_entity" if side == "from_entity" else "from_entity"      # + keeps SQLite on the index of side
                where = ["r.ns=?", f"r.{side} IN ({','.join('?' * len(chunk))})", f"+r.{other} IS NOT NULL"]
                args: list = [ns, *chunk]
                if rtypes:
                    where.append(f"r.type IN ({','.join('?' * len(rtypes))})")
                    args += list(rtypes)
                self._at(at, where, args)
                lim = f" LIMIT {int(cap) - len(out) + 1}" if cap else ""
                for r in self.q(f"{self.REL_SELECT} WHERE {' AND '.join(where)} ORDER BY r.id{lim}", *args):
                    if r["id"] not in seen:
                        seen.add(r["id"])
                        out.append(self._rel(r))
                if cap and len(out) > cap:
                    return out
        return out

    def neighbors(self, ns: str, eid: str, depth=1, rtype=None, direction="both", limit=500, at=None) -> dict:
        """entities within depth hops of one, and the relations between them"""
        start = self.follow(ns, eid)
        if not start:
            raise NotFound(f"no entity {eid}")
        seen, frontier, edges = {start: 0}, [start], {}
        rtypes = [t for t in (rtype.split(",") if isinstance(rtype, str) else rtype or []) if t]
        for d in range(1, max(1, int(depth)) + 1):
            nxt = []
            for r in self._touching(ns, frontier, direction, rtypes, at, cap=limit * 20):
                for here, there, ok in ((r["from_entity"], r["to_entity"], direction in ("both", "out")),
                                        (r["to_entity"], r["from_entity"], direction in ("both", "in"))):
                    if ok and here in frontier:
                        edges[r["id"]] = r
                        if there not in seen and len(seen) < limit:
                            seen[there] = d
                            nxt.append(there)
            frontier = nxt
            if not frontier:
                break
        nodes = [{**self._entity_row(r), "depth": seen[r["id"]]} for r in self._entity_rows(ns, list(seen))]
        return {"root": start, "entities": nodes, "relations": [e for e in edges.values() if e["from_entity"] in seen and e["to_entity"] in seen],
                "kind_info": self._kind_info(ns)}

    def impact(self, ns: str, eid: str, direction="downstream", depth=6, limit=500, at=None) -> dict:
        """what a failure here would reach (downstream), or whose failure would reach here (upstream): the entities
        along the relations the ontology marks with impact, nearest first, without the entity itself. Only relations
        valid now, or at a time."""
        if direction not in ("upstream", "downstream"):
            raise Invalid("direction is upstream or downstream")
        start = self.follow(ns, eid)
        if not start:
            raise NotFound(f"no entity {eid}")
        types = self.ontology(ns).impact_types()
        # going the way a relation points is an "out" step, going against it an "in" step
        steps = [(way, [t for t, side in types.items() if (side == direction) == (way == "out")]) for way in ("out", "in")]
        seen: dict[str, tuple[int, str | None]] = {start: (0, None)}
        frontier, truncated = [start], False
        for d in range(1, max(1, int(depth)) + 1):
            nxt: list[str] = []
            for way, rtypes in steps:
                if not rtypes:
                    continue
                for r in self._touching(ns, frontier, way, rtypes, at or _now_iso()):
                    there = r["to_entity"] if way == "out" else r["from_entity"]
                    if there in seen:
                        continue
                    if len(seen) > limit:
                        truncated = True
                        break
                    seen[there] = (d, r["type"])
                    nxt.append(there)
            frontier = nxt
            if not frontier or truncated:
                break
        rows = [{**self._entity_row(r), "depth": seen[r["id"]][0], "via": seen[r["id"]][1]}
                for r in self._entity_rows(ns, [i for i in seen if i != start])]
        return {"root": start, "direction": direction, "relation_types": types, "truncated": truncated,
                "entities": sorted(rows, key=lambda e: (e["depth"], e["name"] or "", e["id"]))}

    def _entity_rows(self, ns: str, ids: list[str]) -> list:
        out = []
        for i in range(0, len(ids), 500):
            chunk = ids[i:i + 500]
            out += self.q(f"SELECT * FROM entity WHERE ns=? AND id IN ({','.join('?' * len(chunk))})", ns, *chunk)
        return out

    def graph(self, ns: str, kind=None, rtype=None, at=None) -> dict:
        """the whole namespace: entities and the relations between them (relations within one entity left out)"""
        ents = self.entities(ns, kind=kind, limit=10 ** 9)["entities"]
        ids = {e["id"] for e in ents}
        where, args = ["r.ns=?", "r.from_entity IS NOT NULL", "r.to_entity IS NOT NULL", "r.from_entity != r.to_entity"], [ns]
        if rtype:
            where.append("r.type=?")
            args.append(rtype)
        self._at(at, where, args)
        rels = [self._rel(r) for r in self.q(f"{self.REL_SELECT} WHERE {' AND '.join(where)} ORDER BY r.id", *args)
                if r["from_entity"] in ids and r["to_entity"] in ids]
        return {"entities": ents, "relations": rels}

    # ------------------------------------------------------------------ hierarchies
    def _hier_spec(self, ns: str, hierarchy: str | None = None, types=None) -> tuple[str, dict]:
        """a declared hierarchy, or an ad hoc one from relation types (child -> parent, no rules)"""
        types = [t for t in (types.split(",") if isinstance(types, str) else types or []) if t]
        if types:
            return ",".join(types), {"label": ", ".join(types), "description": "", "relations": types, "direction": "up",
                                     "single_parent": True, "contains": True, "max_depth": None, "kinds": {}, "where": {}}
        try:
            return self.ontology(ns).hierarchy(hierarchy)
        except KeyError as e:
            raise (NotFound if hierarchy else Invalid)(str(e).strip("'\""))

    @staticmethod
    def _sides(spec: dict) -> tuple[str, str]:
        """(the child's column, the parent's column) on a relation row"""
        return ("from_entity", "to_entity") if spec["direction"] == "up" else ("to_entity", "from_entity")

    @staticmethod
    def _links(spec: dict, p: str = "r") -> tuple[str, list]:
        """the relations a hierarchy is made of, as SQL and its arguments: its types and, with ``where``, only those
        whose attributes have one of the values it names"""
        sql, args = f"{p}.type IN ({','.join('?' * len(spec['relations']))})", list(spec["relations"])
        for attr, values in spec["where"].items():
            sql += f" AND json_extract({p}.attributes, ?) IN ({','.join('?' * len(values))})"
            args += [f'$."{attr}"', *values]
        return sql, args

    def _edges(self, ns: str, spec: dict, side: str, ids: list[str], at: str | None, per: int | None = None) -> list:
        """the links of a hierarchy whose `side` end is one of ids (both ends mapped, no loops), with the other end's
        entity; per: at most this many for each id, ordered by kind and name. Two things are linked once, however many
        sources say so, by the relation stored first"""
        child, parent = self._sides(spec)
        other = parent if side == child else child
        links, link_args = self._links(spec)
        out = []
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            where = ["r.ns=?", f"r.{side} IN ({','.join('?' * len(chunk))})", links,
                     f"r.{other} IS NOT NULL", "r.from_entity != r.to_entity"]
            args: list = [ns, *chunk, *link_args]
            self._at(at or _now_iso(), where, args)
            # the + keeps SQLite on the index of the ids asked for, not one that gives the grouping its order
            sql = (f"SELECT r.type, l.here, e.id, e.kind, e.name, e.members, e.sources, "
                   f"ROW_NUMBER() OVER (PARTITION BY l.here ORDER BY e.kind, e.name COLLATE NOCASE, e.id) n "
                   f"FROM (SELECT min(r.id) rid, r.{side} here, r.{other} there FROM relation r WHERE {' AND '.join(where)} GROUP BY r.{side}, +r.{other}) l "
                   f"JOIN relation r ON r.id=l.rid JOIN entity e ON e.ns=r.ns AND e.id=l.there")
            if per:
                sql = f"SELECT * FROM ({sql}) WHERE n <= {int(per)}"
            out += self.q(sql + " ORDER BY here, n", *args)
        return out

    def _counts(self, ns: str, spec: dict, ids: list[str], at: str | None) -> dict:
        """{parent id: {child kind: how many}} for each of ids"""
        child, parent = self._sides(spec)
        links, link_args = self._links(spec)
        out: dict = {}
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            where = ["r.ns=?", f"r.{parent} IN ({','.join('?' * len(chunk))})", links,
                     "r.from_entity != r.to_entity"]
            args: list = [ns, *chunk, *link_args]
            self._at(at or _now_iso(), where, args)
            for r in self.q(f"SELECT r.{parent} p, coalesce(e.kind, '') k, count(DISTINCT r.{child}) c FROM relation r JOIN entity e ON e.ns=r.ns "
                            f"AND e.id=r.{child} WHERE {' AND '.join(where)} GROUP BY 1, 2", *args):
                out.setdefault(r["p"], {})[r["k"]] = r["c"]
        return out

    @staticmethod
    def _node(r) -> dict:
        return {"id": r["id"], "kind": r["kind"] or "", "name": r["name"] or "", "records": r["members"],
                "sources": json.loads(r["sources"] or "[]")}

    def roots(self, ns: str, hierarchy: str | None = None, types=None, at: str | None = None, limit=200) -> list[dict]:
        """the tops of a hierarchy: things with children in it and no parent"""
        name, spec = self._hier_spec(ns, hierarchy, types)
        child, parent = self._sides(spec)
        r_links, r_args = self._links(spec)
        x_links, x_args = self._links(spec, "x")
        w1, a1 = [], []
        self._at(at or _now_iso(), w1, a1, "r.")
        w2, a2 = [], []
        self._at(at or _now_iso(), w2, a2, "x.")
        rows = self.q(
            f"SELECT e.* FROM entity e WHERE e.ns=? AND e.merged_into IS NULL AND e.retired=0 AND e.id IN ("
            f"SELECT DISTINCT r.{parent} FROM relation r WHERE r.ns=? AND {r_links} AND r.{parent} IS NOT NULL "
            f"AND r.from_entity != r.to_entity {''.join(' AND ' + w for w in w1)}) AND NOT EXISTS (SELECT 1 FROM relation x "
            f"WHERE x.ns=? AND x.{child}=e.id AND {x_links} AND x.{parent} IS NOT NULL AND x.from_entity != x.to_entity"
            f"{''.join(' AND ' + w for w in w2)}) ORDER BY e.kind, e.name COLLATE NOCASE LIMIT ?",
            ns, ns, *r_args, *a1, ns, *x_args, *a2, limit)
        return [self._node(r) for r in rows]

    def tree(self, ns: str, ref=None, hierarchy: str | None = None, types=None, depth=2, limit=25, at: str | None = None,
             nodes: int | None = None) -> dict:
        """What sits under a thing in a hierarchy, depth levels down, at most limit children under each (the rest
        counted by kind). With no ref, from the hierarchy's roots. -> {hierarchy, label, roots: [node]}, where a
        node is {id, kind, name, records, children: [node], children_total, kinds: {kind: n}, more}. nodes: list about
        this many things at most, nearest the top first; a thing whose children don't fit has them counted, not listed."""
        name, spec = self._hier_spec(ns, hierarchy, types)
        if ref:
            eid = self.follow(ns, ref) if ENTITY_ID.match(str(ref)) else self.resolve_one(ns, ref)
            if not eid:
                raise NotFound(f"{ref} names no single entity")
            tops = [self._node(r) for r in self._entity_rows(ns, [eid])]
        else:
            tops = self.roots(ns, name if not types else None, types, at)
        child, parent = self._sides(spec)
        level, depth = tops, max(0, min(int(depth), 12))
        seen = {n["id"] for n in tops}
        for _ in range(depth):
            if not level:
                break
            ids = [n["id"] for n in level]
            counts = self._counts(ns, spec, ids, at)
            if nodes is not None:                     # open what fits, whole; the rest stay closed
                fits, room = [], nodes - len(seen)
                for i in ids:
                    n_kids = min(limit, sum(counts.get(i, {}).values()))
                    if n_kids <= room:
                        fits.append(i)
                        room -= n_kids
                ids = fits
            kids: dict = {}
            for r in self._edges(ns, spec, parent, ids, at, per=limit):
                kids.setdefault(r["here"], []).append({**self._node(r), "via": r["type"]})
            nxt = []
            for n in level:
                c = counts.get(n["id"], {})
                n["kinds"], n["children_total"] = c, sum(c.values())
                n["children"] = []
                for k in kids.get(n["id"], []):
                    if k["id"] in seen:              # a cycle or a second parent: show it, don't descend again
                        k["seen"] = True
                    else:
                        seen.add(k["id"])
                        nxt.append(k)
                    n["children"].append(k)
                n["more"] = n["children_total"] - len(n["children"])
            level = nxt
        for n in level:                               # the last level: how much is under each, not what
            n.setdefault("children", [])
        if level:
            counts = self._counts(ns, spec, [n["id"] for n in level], at)
            for n in level:
                c = counts.get(n["id"], {})
                n["kinds"], n["children_total"], n["more"] = c, sum(c.values()), sum(c.values())
        return {"hierarchy": name, "label": spec["label"], "relations": spec["relations"], "direction": spec["direction"],
                "kind_info": self._kind_info(ns), "roots": tops}

    def path(self, ns: str, ref, hierarchy: str | None = None, types=None, at: str | None = None) -> dict:
        """Where a thing sits: its ancestors up to the top of a hierarchy. -> {hierarchy, entity, paths}, each path
        a list of nodes from the top down to the thing (more than one path only when something has two parents)."""
        name, spec = self._hier_spec(ns, hierarchy, types)
        eid = self.follow(ns, ref) if ENTITY_ID.match(str(ref)) else self.resolve_one(ns, ref)
        if not eid:
            raise NotFound(f"{ref} names no single entity")
        child, parent = self._sides(spec)
        start = self._node(self._entity_rows(ns, [eid])[0])
        done, todo, cycle = [], [[start]], False
        while todo and len(done) < 20:
            p = todo.pop()
            ups = self._edges(ns, spec, child, [p[-1]["id"]], at)
            if not ups or len(p) > 64:
                done.append(p)
                continue
            for r in ups:
                if any(n["id"] == r["id"] for n in p):
                    cycle = True
                    done.append(p + [{**self._node(r), "via": r["type"], "cycle": True}])
                else:
                    p[-1]["via"] = r["type"]
                    todo.append([dict(n) for n in p] + [self._node(r)])
        paths = [list(reversed(p)) for p in done]
        paths.sort(key=lambda p: (-len(p), [n["name"] for n in p]))
        return {"hierarchy": name, "label": spec["label"], "relations": spec["relations"], "entity": eid, "paths": paths,
                "cycle": cycle, "kind_info": self._kind_info(ns)}

    def _kind_info(self, ns: str) -> dict:
        """each declared kind's label and color, for a view to draw with"""
        return {k: {"label": v.get("label") or k, "color": v.get("color"), "class": v.get("class")} for k, v in self.ontology(ns).kinds.items()}

    def links_of(self, ns: str, hierarchy: str) -> list[tuple[str, str]]:
        """every link of a hierarchy now -> [(child, parent)]"""
        _, spec = self._hier_spec(ns, hierarchy)
        child, parent = self._sides(spec)
        links, args = self._links(spec)
        where, args = ["r.ns=?", links, "r.from_entity IS NOT NULL", "r.to_entity IS NOT NULL", "r.from_entity != r.to_entity"], [ns, *args]
        self._at(_now_iso(), where, args)
        return [(r["c"], r["p"]) for r in self.q(f"SELECT DISTINCT r.{child} c, r.{parent} p FROM relation r WHERE {' AND '.join(where)}", *args)]

    def impact_links(self, ns: str) -> list[tuple[str, str]]:
        """every relation a failure travels along now -> [(what fails, what that reaches)]"""
        types = self.ontology(ns).impact_types()
        where, args = ["r.ns=?", f"r.type IN ({','.join('?' * len(types))})", "r.from_entity IS NOT NULL", "r.to_entity IS NOT NULL"], [ns, *types]
        self._at(_now_iso(), where, args)
        rows = self.q(f"SELECT r.type t, r.from_entity a, r.to_entity b FROM relation r WHERE {' AND '.join(where)} ORDER BY r.id", *args)
        return [(r["b"], r["a"]) if types[r["t"]] == "upstream" else (r["a"], r["b"]) for r in rows]

    def with_attribute(self, ns: str, name: str) -> list:
        """the live things that have an attribute"""
        return self.q("SELECT id, kind, name, attributes FROM entity WHERE ns=? AND merged_into IS NULL AND retired=0 "
                      "AND json_type(attributes, ?) IS NOT NULL ORDER BY kind, name COLLATE NOCASE, id", ns, f'$."{name}"')

    def hierarchies(self, ns: str) -> list[dict]:
        """each declared hierarchy with its size and how many problems it has"""
        out = []
        for name, spec in self.ontology(ns).hierarchies.items():
            c = self.hierarchy_check(ns, name)
            out.append({"name": name, "physical": name == self.ontology(ns).physical, **{k: spec[k] for k in ("label", "description", "relations", "direction",
                                                                 "single_parent", "contains", "max_depth", "kinds", "where")},
                        **c["stats"], "outside": c["outside"], "problems": c["total"], "by_rule": c["by_rule"]})
        return out

    def hierarchy_check(self, ns: str, hierarchy: str | None = None, limit=500) -> dict:
        """Check one hierarchy's rules against the graph as it is now: two parents (single_parent), a kind under a
        parent it may not have (kinds.K.parents), a kind with no parent where one is required (kinds.K.required),
        a cycle, and deeper than max_depth. -> {hierarchy, stats, outside, total, by_rule, problems}, where outside
        counts the things that have no place in it, for each kind that sits under something: {kind: {outside, total}}"""
        name, spec = self._hier_spec(ns, hierarchy)
        cache = self._hier.setdefault(ns, {})
        if name in cache:
            c = cache[name]
            return {**c, "problems": c["problems"][:limit]}
        child, parent = self._sides(spec)
        links, link_args = self._links(spec)
        x_links, x_args = self._links(spec, "x")
        where, args = [], []
        self._at(_now_iso(), where, args)
        rows = self.q(f"SELECT r.{child} c, r.{parent} p, r.id, r.type FROM relation r WHERE r.ns=? AND {links} "
                      f"AND r.from_entity IS NOT NULL AND r.to_entity IS NOT NULL AND {' AND '.join(where)}",
                      ns, *link_args, *args)
        ups: dict[str, set] = {}
        loops = []
        for r in rows:
            if r["c"] == r["p"]:
                loops.append(r)
            else:
                ups.setdefault(r["c"], set()).add(r["p"])
        nodes = set(ups) | {p for ps in ups.values() for p in ps}
        info = {r["id"]: r for r in self._entity_rows(ns, list(nodes))} if len(nodes) < 200000 else None

        def meta(i):
            r = info.get(i) if info is not None else (self._entity_rows(ns, [i]) or [None])[0]
            return {"entity": i, "kind": (r["kind"] if r else "") or "", "name": (r["name"] if r else "") or ""}

        def kind_of(i):
            r = info.get(i) if info is not None else (self._entity_rows(ns, [i]) or [None])[0]
            return (r["kind"] if r else "") or ""

        probs: list[dict] = []
        by: dict[str, int] = {}

        def add(rule, i, **kw):
            by[rule] = by.get(rule, 0) + 1
            if len(probs) < 2000:
                probs.append({"type": "hierarchy", "hierarchy": name, "rule": rule, **meta(i), **kw})

        for r in loops:
            add("cycle", r["c"], relation=r["id"], detail=f"{r['type']} itself")
        if spec["single_parent"]:
            for c, ps in ups.items():
                if len(ps) > 1:
                    add("parents", c, parents=sorted(ps), detail=f"{len(ps)} parents: " + ", ".join(meta(p)["name"] or p for p in sorted(ps)))
        for k, rule in spec["kinds"].items():
            if rule["parents"]:
                ok = set(rule["parents"])
                for c, ps in ups.items():
                    if kind_of(c) == k:
                        for p in sorted(ps):
                            if kind_of(p) not in ok:
                                add("parent_kind", c, parent=p, detail=f"under a {kind_of(p) or 'thing with no kind'} "
                                    f"({meta(p)['name'] or p}); a {k} goes under {', '.join(rule['parents'])}")
            if rule["required"]:
                for r in self.q(f"SELECT id, kind, name FROM entity e WHERE e.ns=? AND e.kind=? AND e.merged_into IS NULL AND e.retired=0 "
                                f"AND NOT EXISTS (SELECT 1 FROM relation x WHERE x.ns=? AND x.{child}=e.id AND {x_links} "
                                f"AND x.{parent} IS NOT NULL AND x.from_entity != x.to_entity) ORDER BY e.name", ns, k, ns, *x_args):
                    by["orphan"] = by.get("orphan", 0) + 1
                    if len(probs) < 2000:
                        probs.append({"type": "hierarchy", "hierarchy": name, "rule": "orphan", "entity": r["id"], "kind": r["kind"],
                                      "name": r["name"], "detail": f"a {k} needs a parent: " + (", ".join(rule["parents"]) or "any")})
        # depth below the top, and cycles: a walk up from every node, each node finished once
        depth: dict[str, int] = {}
        in_cycle: set = set()
        for n in nodes:
            if n in depth:
                continue
            stack, grey = [(n, iter(ups.get(n, ())))], {n}
            while stack:
                x, it = stack[-1]
                for p in it:
                    if p in depth:
                        continue
                    if p in grey:
                        if p not in in_cycle:
                            in_cycle.add(p)
                            add("cycle", p, detail="its ancestors lead back to it")
                        continue
                    grey.add(p)
                    stack.append((p, iter(ups.get(p, ()))))
                    break
                else:
                    stack.pop()
                    grey.discard(x)
                    depth[x] = 1 + max((depth[p] for p in ups.get(x, ()) if p in depth), default=-1)
        md = spec["max_depth"]
        if md:
            for n, d in sorted(depth.items(), key=lambda kv: -kv[1]):
                if d <= md:
                    break
                add("depth", n, depth=d, detail=f"{d} levels below the top; at most {md}")
        roots = sum(1 for n in nodes if n not in ups)
        stats = {"nodes": len(nodes), "edges": len({(r["c"], r["p"]) for r in rows}), "roots": roots, "depth": max(depth.values(), default=0)}
        outside = {}
        if info is not None:
            placed: dict[str, int] = {}
            for n in nodes:
                placed[kind_of(n)] = placed.get(kind_of(n), 0) + 1
            under = {kind_of(c) for c in ups}
            for r in self.q("SELECT coalesce(kind, '') k, count(*) c FROM entity WHERE ns=? AND merged_into IS NULL AND retired=0 GROUP BY 1", ns):
                if r["k"] in under and r["c"] > placed[r["k"]]:
                    outside[r["k"]] = {"outside": r["c"] - placed[r["k"]], "total": r["c"]}
        order = {"cycle": 0, "parents": 1, "parent_kind": 2, "orphan": 3, "depth": 4}
        probs.sort(key=lambda p: (order.get(p["rule"], 9), p.get("kind") or "", p.get("name") or ""))
        cache[name] = {"hierarchy": name, "label": spec["label"], "stats": stats, "outside": outside, "total": sum(by.values()),
                       "by_rule": by, "problems": probs}
        return {**cache[name], "problems": probs[:limit]}

    def hierarchy_issues(self, ns: str) -> list[dict]:
        out = []
        for name in self.ontology(ns).hierarchies:
            out += self.hierarchy_check(ns, name, limit=500)["problems"]
        return out

    # ------------------------------------------------------------------ export and import
    def export(self, ns: str) -> dict:
        """what can't be rebuilt from the sources: the ontology, decisions and overrides (and, for a full copy,
        records and relations), with the crosswalk so ids survive a restore"""
        self.ensure_ns(ns, create=False)
        recs = self.records(ns, limit=10 ** 9)["records"]
        fixes = self.edits.corrections(ns)
        return {"namespace": ns, "exported_at": _now_iso(), "ontology": self.ontology(ns).doc,
                "records": [{k: r[k] for k in ("source", "key", "kind", "name", "identifiers", "attributes", "observed_at")} for r in recs],
                "relations": [{"source": r["source"], "key": r["key"], "type": r["type"], "from": r["from"], "to": r["to"],
                               "attributes": r["attributes"], "valid_from": r["valid_from"], "valid_to": r["valid_to"],
                               "confidence": r["confidence"], **({"by": r["by"]} if r.get("by") else {})}
                              for r in self.relations(ns, limit=10 ** 9)["relations"] if (r["source"], r["key"]) not in fixes] +
                             [{"source": src, "key": key, "type": s[0], "from": s[1], "to": s[2], "attributes": json.loads(s[3] or "{}"),
                               "valid_from": s[4], "valid_to": s[5], "confidence": s[6]} for (src, key), f in fixes.items() if (s := f["said"])],
                **self.edits.export(ns),
                "decisions": [{**{k: d[k] for k in ("id", "a", "b", "by", "why")}, "same": bool(d["same"]),
                               **({"split": d["split"]} if d["split"] is not None else {}),
                               **({"replaced": json.loads(d["replaced"])} if d["replaced"] else {})}
                              for d in self.q("SELECT * FROM decision WHERE ns=? ORDER BY id", ns)],
                "overrides": [{"entity": r["entity"], "field": r["field"], "value": json.loads(r["value"]), "by": r["by"], "at": r["at"]}
                              for r in self.q("SELECT * FROM override WHERE ns=?", ns)],
                "crosswalk": {r["ref"]: r["entity"] for r in recs if r["entity"]},
                "gone": {f"{r['source']}:{r['key']}": r["entity"] for r in self.q("SELECT * FROM record_gone WHERE ns=?", ns)},
                "merged": {r["id"]: r["merged_into"] for r in self.q("SELECT id, merged_into FROM entity WHERE ns=? AND merged_into IS NOT NULL", ns)}}

    def import_(self, ns: str, doc: dict) -> dict:
        """load an export into an empty namespace, keeping its entity ids. All or nothing: if any part fails, the
        namespace is left as it was."""
        if self.q("SELECT 1 FROM record WHERE ns=? LIMIT 1", ns):
            raise Invalid(f"namespace {ns} already has records: import into an empty one")
        try:
            with self._tx():
                return self._import(ns, doc)
        except (KeyError, TypeError, AttributeError) as e:
            self._forget(ns)
            raise Invalid(f"not a Lattice export: {type(e).__name__} {e}")
        except Exception:
            self._forget(ns)
            raise

    def _forget(self, ns: str) -> None:
        """drop everything held in memory for a namespace (after a rollback, it may describe writes that never were)"""
        self._changed(ns)
        for cache in (self._onto, self._suggest, self._model, self._queue, self._live, self._similar):
            cache.pop(ns, None)

    def _import(self, ns: str, doc: dict) -> dict:
        if not isinstance(doc, dict):
            raise Invalid("an import is a mapping: what lattice export writes")
        self.set_ontology(ns, doc.get("ontology") or {}, resolve=False)
        self.put_records(ns, doc.get("records") or [], resolve=False)
        now = time.time()
        for ref, eid in (doc.get("crosswalk") or {}).items():
            src, key = ref.split(":", 1)
            self.db.execute("UPDATE record SET entity=? WHERE ns=? AND source=? AND key=?", (eid, ns, src, key))
            self.db.execute("INSERT OR IGNORE INTO entity (ns, id, kind, name, attributes, conflicts, sources, members, created, updated) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?)", (ns, eid, "", "", "{}", "{}", "[]", 0, now, now))
        for ref, eid in (doc.get("gone") or {}).items():      # records that may come back, and what they were
            src, key = ref.split(":", 1)
            self.db.execute("INSERT OR REPLACE INTO record_gone (ns, source, key, entity) VALUES (?,?,?,?)", (ns, src, key, eid))
            if eid not in (doc.get("merged") or {}):
                self.db.execute("INSERT OR IGNORE INTO entity (ns, id, kind, name, attributes, conflicts, sources, members, retired, created, updated) "
                                "VALUES (?,?,?,?,?,?,?,?,1,?,?)", (ns, eid, "", "", "{}", "{}", "[]", 0, now, now))
        for old, into in (doc.get("merged") or {}).items():
            self.db.execute("INSERT OR IGNORE INTO entity (ns, id, kind, name, attributes, conflicts, sources, members, merged_into, created, updated) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (ns, old, "", "", "{}", "{}", "[]", 0, into, now, now))
        splits: dict = {}                            # a split's id in the export -> here: its first decision's
        ids: list[tuple[int, int]] = []              # (a decision's id in the export, here), in order
        aside: list[tuple[int, list]] = []           # what a decision set aside, which says since which decision
        for d in doc.get("decisions") or []:
            cur = self.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at) VALUES (?,?,?,?,?,?,?)",
                                  (ns, d["a"], d["b"], int(bool(d["same"])), d.get("by") or "", d.get("why") or "", now))
            here = int(cur.lastrowid or 0)
            if d.get("id") is not None:
                ids.append((int(d["id"]), here))
            if d.get("replaced"):
                aside.append((here, d["replaced"]))
            if d.get("split") is not None:
                self.db.execute("UPDATE decision SET split=? WHERE id=?",
                                (splits.setdefault(d["split"], here), here))
        for did, held in aside:                      # the last decision here made up to then
            rows = [{"a": str(x["a"]), "b": str(x["b"]), "by": x.get("by") or "", "why": x.get("why") or "", "at": x.get("at") or now,
                     "aside": max((now_id for was, now_id in ids if was <= int(x["aside"])), default=0)} for x in held]
            self.db.execute("UPDATE decision SET replaced=? WHERE id=?", (_j(rows), did))
        for o in doc.get("overrides") or []:
            self.db.execute("INSERT OR REPLACE INTO override (ns, entity, field, value, by, at) VALUES (?,?,?,?,?,?)",
                            (ns, o["entity"], o["field"], _j(o["value"]), o.get("by") or "", o.get("at") or now))
        self.put_relations(ns, doc.get("relations") or [])
        for r in doc.get("relations") or []:
            if r.get("by"):
                self.db.execute("UPDATE relation SET by=? WHERE ns=? AND source=? AND rkey=?", (r["by"], ns, r["source"], r["key"]))
        self.edits.import_(ns, doc)
        return self.resolve(ns, cause={"what": "import"})
