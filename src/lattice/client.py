"""A small Python client for Lattice's API, for connectors and scripts.

    from lattice.client import Lattice

    lt = Lattice("http://lattice.local:8095", "crm", token=os.environ.get("LATTICE_TOKEN"))
    lt.put_ontology(yaml.safe_load(open("ontology.yaml")))
    lt.put_records("crm", records, replace=True)         # this source's full set: records not in it are removed
    lt.put_relations("crm", relations, replace=True)
    eid = lt.lookup("email=ana@northwind.example")
    lt.neighbors(eid, depth=2)

Every method returns the API's JSON. An error from Lattice raises LatticeError with its message.
"""
from __future__ import annotations

from urllib.parse import quote

import requests


class LatticeError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"{status}: {message}")
        self.status = status


class Lattice:
    def __init__(self, url: str, namespace: str, token: str | None = None, timeout: float | None = 60, session=None):
        self.url = url.rstrip("/")
        self.ns = namespace
        self.http = session or requests.Session()
        self.timeout = timeout
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}

    def _request(self, method: str, url: str, json=None, params=None, raw=False):
        kw = {"timeout": self.timeout} if self.timeout else {}
        r = self.http.request(method, url, json=json, params=params, headers=self.headers, **kw)
        if r.status_code >= 400:
            try:
                msg = r.json().get("error") or r.text
            except ValueError:
                msg = r.text
            raise LatticeError(r.status_code, msg)
        return (r.content if raw == "bytes" else r.text) if raw else r.json()

    def _call(self, method: str, path: str, json=None, params=None, raw=False):
        return self._request(method, f"{self.url}/api/ns/{quote(self.ns, safe='')}{path}", json=json, params=params, raw=raw)

    # the service
    def service(self):
        """the version, public settings and every namespace's name"""
        return self._request("GET", f"{self.url}/api/")

    # namespace and ontology
    def info(self):
        return self._call("GET", "")

    def ontology(self):
        return self._call("GET", "/ontology")

    def ontology_yaml(self) -> str:
        return self._call("GET", "/ontology", params={"format": "yaml"}, raw=True)

    def ontology_report(self):
        """what the namespace's records and relations use next to what its ontology declares"""
        return self._call("GET", "/ontology/report")

    def put_ontology(self, doc: dict):
        return self._call("PUT", "/ontology", json=doc)

    # writes
    def put_records(self, source: str, records: list, replace: bool = False, resolve: bool = True):
        return self._call("POST", "/records", json={"source": source, "replace": replace, "records": records},
                          params=None if resolve else {"resolve": "false"})

    def delete_record(self, source: str, key: str):
        return self._call("DELETE", f"/records/{quote(source, safe='')}/{quote(key, safe='')}")

    def put_relations(self, source: str, relations: list, replace: bool = False):
        return self._call("POST", "/relations", json={"source": source, "replace": replace, "relations": relations})

    def delete_relation(self, rid: int):
        return self._call("DELETE", f"/relations/{int(rid)}")

    def resolve(self, cause: str | None = None):
        return self._call("POST", "/resolve", json={"cause": cause} if cause else None)

    def sync(self, sources: list, dry_run: bool = False, force: bool = False, min_ratio: float = 0.5):
        """several sources' full sets at once, then one resolve: sources is [{source, records, relations}] (leave a
        key out to leave that part of the source alone). dry_run: say what would change, changing nothing."""
        return self._call("POST", "/sync", json={"sources": sources, "dry_run": dry_run, "force": force,
                                                 "min_ratio": min_ratio})

    def decide(self, a: str, b: str, same: bool, by: str = "", why: str = ""):
        return self._call("POST", "/decisions", json={"a": a, "b": b, "same": same, "by": by, "why": why})

    def decide_many(self, decisions: list, by: str = "", why: str = ""):
        """several decisions ({a, b, same, by?, why?}), then one resolve"""
        return self._call("POST", "/decisions", json={"decisions": decisions, "by": by, "why": why})

    def split(self, entity: str, record: str, by: str = "", why: str = ""):
        """split one record off its thing, apart from all of the others; undecide(id) takes the whole split back"""
        return self._call("POST", f"/entities/{entity}/split", json={"record": record, "by": by, "why": why})

    def decisions(self):
        return self._call("GET", "/decisions")["decisions"]

    def undecide(self, did: int):
        return self._call("DELETE", f"/decisions/{int(did)}")

    def set_overrides(self, entity: str, fields: dict, by: str = ""):
        return self._call("PUT", f"/entities/{entity}/overrides", json={"fields": fields, "by": by})

    def edit(self, changes: list, by: str = "", why: str = "", dry_run: bool = False):
        """changes a person makes by hand, all or none, as one edit that undo_edit takes back. Each is {do: set, add, relate,
        correct, unrelate, restore or retire, ...}: see lattice.edits. dry_run: say what each would do"""
        return self._call("POST", "/edits", json={"changes": changes, "by": by, "why": why, "dry_run": dry_run})

    def undo_edit(self, eid: int, by: str = ""):
        return self._call("DELETE", f"/edits/{int(eid)}", params={"by": by} if by else None)

    # reads
    def edits(self, limit: int = 100, offset: int = 0):
        """{total, edits}: what people changed by hand, newest first"""
        return self._call("GET", "/edits", params={"limit": limit, "offset": offset})

    def retired(self):
        """the things people retired, with why and what each was, and the records a source still sends"""
        return self._call("GET", "/retired")["retired"]

    def fields(self, kind: str | None = None, relation: str | None = None):
        """the attributes in use on entities of a kind, or relations of a type, with their common values"""
        params = {k: v for k, v in {"kind": kind, "relation": relation}.items() if v is not None}
        return self._call("GET", "/fields", params=params)["fields"]

    def lookup(self, ref: str) -> str | None:
        """a reference -> the one entity it names, or None (none, or more than one)"""
        hits = self._call("GET", "/lookup", params={"ref": ref})["entities"]
        return hits[0] if len(hits) == 1 else None

    def lookup_all(self, ref: str) -> list:
        """a reference -> every entity it names"""
        return self._call("GET", "/lookup", params={"ref": ref})["entities"]

    def lookup_many(self, refs: list) -> dict:
        return self._call("POST", "/lookup", json={"refs": refs})["entities"]

    def match(self, text: str, scheme: str | None = None, prefix: str = "", classes: list | None = None, limit: int = 5) -> list:
        """words written elsewhere -> the things they could mean, best first, each with a score and why"""
        params = {"text": text, "scheme": scheme, "prefix": prefix or None, "class": classes, "limit": limit}
        return self._call("GET", "/match", params={k: v for k, v in params.items() if v is not None})["things"]

    def entity(self, entity: str):
        return self._call("GET", f"/entities/{entity}")

    def entities(self, kind: str | None = None, q: str | None = None, limit: int = 100, offset: int = 0, source: str | None = None,
                 cls: str | None = None, interface: str | None = None):
        """live entities; ``cls`` is a class the ontology gives kinds: place, equipment, reading or group; ``interface`` is
        one the ontology declares, whatever the kind"""
        params = {k: v for k, v in {"kind": kind, "class": cls, "interface": interface, "q": q, "source": source, "limit": limit, "offset": offset}.items() if v is not None}
        return self._call("GET", "/entities", params=params)

    def neighbors(self, entity: str, depth: int = 1, type: str | None = None, direction: str = "both", at: str | None = None):
        params = {"depth": depth, "direction": direction, **({"type": type} if type else {}), **({"at": at} if at else {})}
        return self._call("GET", f"/entities/{entity}/neighbors", params=params)

    def impact(self, entity: str, direction: str = "downstream", depth: int = 6, at: str | None = None):
        """what a failure of the entity would reach (downstream), or whose failure would reach it (upstream)"""
        params = {"direction": direction, "depth": depth, **({"at": at} if at else {})}
        return self._call("GET", f"/entities/{entity}/impact", params=params)

    def interfaces(self, limit: int = 500):
        """each interface the ontology declares: its signals and verbs, the kinds and how many things have it, and which
        of those have nothing to give a signal"""
        return self._call("GET", "/interfaces", params={"limit": limit})["interfaces"]

    # hierarchies
    def hierarchies(self):
        """each hierarchy the ontology declares, with its size and how many problems it has"""
        return self._call("GET", "/hierarchies")["hierarchies"]

    def hierarchy_check(self, name: str, limit: int = 500):
        """a hierarchy's rules checked against the graph: {stats, total, by_rule, problems}"""
        return self._call("GET", f"/hierarchies/{quote(name, safe='')}/check", params={"limit": limit})

    def tree(self, ref: str | None = None, hierarchy: str | None = None, type: str | None = None, depth: int = 2,
             limit: int = 25, at: str | None = None, nodes: int | None = None):
        """what sits under a thing (or, with no ref, under the hierarchy's roots), depth levels down; nodes: about
        this many things at most, the rest counted"""
        params = {k: v for k, v in {"root": ref, "type": type, "depth": depth, "limit": limit, "at": at, "nodes": nodes}.items() if v is not None}
        return self._call("GET", f"/hierarchies/{quote(hierarchy or '-', safe='')}/tree", params=params)

    def path(self, ref: str, hierarchy: str | None = None, type: str | None = None, at: str | None = None):
        """where a thing sits: its ancestors, from the top of the hierarchy down to it"""
        params = {k: v for k, v in {"ref": ref, "type": type, "at": at}.items() if v is not None}
        return self._call("GET", f"/hierarchies/{quote(hierarchy or '-', safe='')}/path", params=params)

    def map(self, of: list[str] | None = None):
        """everything with a place, as a GeoJSON FeatureCollection, and which placed thing each of ``of`` is or is in"""
        return self._call("GET", "/map", params={"of": of} if of else {})

    def relations(self, entity: str | None = None, type: str | None = None, at: str | None = None, limit: int = 1000):
        params = {k: v for k, v in {"entity": entity, "type": type, "at": at, "limit": limit}.items() if v}
        return self._call("GET", "/relations", params=params)

    def graph(self, kind: str | None = None, type: str | None = None, at: str | None = None):
        params = {k: v for k, v in {"kind": kind, "type": type, "at": at}.items() if v}
        return self._call("GET", "/graph", params=params)

    def sources(self):
        """each source with its record count and last update"""
        return self._call("GET", "/sources")

    def records(self, source: str | None = None, limit: int = 500, offset: int = 0):
        params = {k: v for k, v in {"source": source, "limit": limit, "offset": offset}.items() if v is not None}
        return self._call("GET", "/records", params=params)

    def record(self, source: str, key: str):
        return self._call("GET", f"/records/{quote(source, safe='')}/{quote(key, safe='')}")

    def suggestions(self, limit: int = 100):
        return self._call("GET", "/suggestions", params={"limit": limit})["suggestions"]

    def queue(self, kind: str | None = None, source: str | None = None, identifier: str | None = None,
              match: str | None = None, band: str | None = None, min_score: float | None = None,
              max_score: float | None = None, sort: str = "score", limit: int = 50, offset: int = 0):
        """the review queue: open suggestions filtered and in priority order, a page at a time, with facet counts"""
        params = {k: v for k, v in {"kind": kind, "source": source, "identifier": identifier, "match": match, "band": band,
                                    "min_score": min_score, "max_score": max_score, "sort": sort, "limit": limit,
                                    "offset": offset}.items() if v is not None}
        return self._call("GET", "/review", params=params)

    def queue_changes(self, since: int = 0, limit: int = 500):
        """pairs that opened or closed in the review queue since a sequence number"""
        return self._call("GET", "/review/changes", params={"since": since, "limit": limit})["changes"]

    def scoring(self):
        """the probabilistic model's prior and per-identifier weights, as fitted at the last resolve"""
        return self._call("GET", "/scoring")

    def issues(self, types: list | None = None):
        return self._call("GET", "/issues", params={"type": ",".join(types)} if types else None)["issues"]

    def events(self, since: int = 0, limit: int = 500, types: list | None = None, entity: str | None = None):
        params = {"since": since, "limit": limit, **({"type": ",".join(types)} if types else {}),
                  **({"entity": entity} if entity else {})}
        return self._call("GET", "/events", params=params)["events"]

    def export(self, format: str = "json"):
        """Lattice's own JSON export (a dict), or bytes in another format: crosswalk.csv, entities.csv,
        entities.jsonl, relations.csv, graphml or neo4j (a zip)"""
        if format == "json":
            return self._call("GET", "/export")
        return self._call("GET", "/export", params={"format": format}, raw="bytes")

    def import_(self, doc: dict):
        """load an export into an empty namespace, keeping its entity ids"""
        return self._call("POST", "/import", json=doc)
