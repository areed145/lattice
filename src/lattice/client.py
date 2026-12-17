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

    def _call(self, method: str, path: str, json=None, params=None):
        kw = {"timeout": self.timeout} if self.timeout else {}
        r = self.http.request(method, f"{self.url}/api/ns/{self.ns}{path}", json=json, params=params, headers=self.headers, **kw)
        if r.status_code >= 400:
            try:
                msg = r.json().get("error") or r.text
            except ValueError:
                msg = r.text
            raise LatticeError(r.status_code, msg)
        return r.json()

    # namespace and ontology
    def info(self):
        return self._call("GET", "")

    def ontology(self):
        return self._call("GET", "/ontology")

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

    def resolve(self):
        return self._call("POST", "/resolve")

    def decide(self, a: str, b: str, same: bool, by: str = "", why: str = ""):
        return self._call("POST", "/decisions", json={"a": a, "b": b, "same": same, "by": by, "why": why})

    def set_overrides(self, entity: str, fields: dict, by: str = ""):
        return self._call("PUT", f"/entities/{entity}/overrides", json={"fields": fields, "by": by})

    # reads
    def lookup(self, ref: str) -> str | None:
        """a reference -> the one entity it names, or None (none, or more than one)"""
        hits = self._call("GET", "/lookup", params={"ref": ref})["entities"]
        return hits[0] if len(hits) == 1 else None

    def lookup_many(self, refs: list) -> dict:
        return self._call("POST", "/lookup", json={"refs": refs})["entities"]

    def entity(self, entity: str):
        return self._call("GET", f"/entities/{entity}")

    def entities(self, kind: str | None = None, q: str | None = None, limit: int = 100, offset: int = 0):
        params = {k: v for k, v in {"kind": kind, "q": q, "limit": limit, "offset": offset}.items() if v is not None}
        return self._call("GET", "/entities", params=params)

    def neighbors(self, entity: str, depth: int = 1, type: str | None = None, direction: str = "both"):
        params = {"depth": depth, "direction": direction, **({"type": type} if type else {})}
        return self._call("GET", f"/entities/{entity}/neighbors", params=params)

    def relations(self, entity: str | None = None, type: str | None = None, at: str | None = None):
        params = {k: v for k, v in {"entity": entity, "type": type, "at": at}.items() if v}
        return self._call("GET", "/relations", params=params)

    def graph(self, kind: str | None = None, type: str | None = None, at: str | None = None):
        params = {k: v for k, v in {"kind": kind, "type": type, "at": at}.items() if v}
        return self._call("GET", "/graph", params=params)

    def suggestions(self, limit: int = 100):
        return self._call("GET", "/suggestions", params={"limit": limit})["suggestions"]

    def events(self, since: int = 0):
        return self._call("GET", "/events", params={"since": since})["events"]

    def export(self):
        return self._call("GET", "/export")
