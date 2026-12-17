"""Exports in formats other tools read: a crosswalk, the merged entities and the relations as CSV or JSON Lines,
the graph as GraphML, and Neo4j's bulk-import CSVs.

Each writer takes what the store already returns (records, entities, relations) and gives back bytes, so the API
serves them and the command line saves them the same way. Lattice's own JSON export stays the backup format:
these are for reading elsewhere, not for restoring.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from xml.sax.saxutils import escape, quoteattr

# name -> (media type, file extension, what it holds)
FORMATS = {
    "json": ("application/json", "json", "Lattice's own export: everything, for a backup or a move (lattice import reads it)"),
    "crosswalk.csv": ("text/csv", "csv", "one row per record: source, key and the entity it belongs to"),
    "entities.csv": ("text/csv", "csv", "one row per entity: its values, sources and identifiers"),
    "entities.jsonl": ("application/x-ndjson", "jsonl", "the same, one JSON object per line"),
    "relations.csv": ("text/csv", "csv", "one row per relation between two entities"),
    "graphml": ("application/graphml+xml", "graphml", "the graph, for Gephi, yEd, NetworkX and others"),
    "neo4j": ("application/zip", "zip", "nodes.csv and relationships.csv for neo4j-admin database import"),
}


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return json.dumps(v, sort_keys=True, default=str)
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _csv(header: list[str], rows) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow([_cell(x) for x in r])
    return buf.getvalue().encode()


def _identifiers_by_entity(records: list[dict]) -> dict[str, dict[str, list[str]]]:
    out: dict = {}
    for r in records:
        if not r.get("entity"):
            continue
        per = out.setdefault(r["entity"], {})
        for s, v in r.get("identifiers") or []:
            v = v.strip()
            if v and v not in per.setdefault(s, []):
                per[s].append(v)
    return out


def crosswalk_csv(records: list[dict]) -> bytes:
    return _csv(["source", "key", "entity", "kind", "name"],
                ([r["source"], r["key"], r.get("entity"), r.get("kind"), r.get("name")] for r in records))


def _entity_rows(entities: list[dict], records: list[dict]):
    ids = _identifiers_by_entity(records)
    schemes = sorted({s for per in ids.values() for s in per})
    attrs = sorted({k for e in entities for k in (e.get("attributes") or {})})
    return ids, schemes, attrs


def entities_csv(entities: list[dict], records: list[dict]) -> bytes:
    """id, kind, name, sources and records, then id.<scheme> columns (values joined by " | "), then attributes,
    the same column names `lattice push` reads"""
    ids, schemes, attrs = _entity_rows(entities, records)
    head = ["id", "kind", "name", "sources", "records", *(f"id.{s}" for s in schemes), *attrs]
    return _csv(head, ([e["id"], e.get("kind"), e.get("name"), " | ".join(e.get("sources") or []), e.get("records"),
                        *(" | ".join(ids.get(e["id"], {}).get(s, [])) for s in schemes),
                        *((e.get("attributes") or {}).get(a) for a in attrs)] for e in entities))


def entities_jsonl(entities: list[dict], records: list[dict]) -> bytes:
    ids = _identifiers_by_entity(records)
    lines = []
    for e in entities:
        lines.append(json.dumps({"id": e["id"], "kind": e.get("kind"), "name": e.get("name"), "sources": e.get("sources") or [],
                                 "records": e.get("records"), "identifiers": ids.get(e["id"], {}),
                                 "attributes": e.get("attributes") or {}, "conflicts": e.get("conflicts") or []},
                                sort_keys=False, default=str))
    return ("\n".join(lines) + ("\n" if lines else "")).encode()


def relations_csv(relations: list[dict]) -> bytes:
    attrs = sorted({k for r in relations for k in (r.get("attributes") or {})})
    return _csv(["id", "type", "from_entity", "to_entity", "from_name", "to_name", "source", "valid_from", "valid_to", "confidence", *attrs],
                ([r["id"], r["type"], r.get("from_entity"), r.get("to_entity"), r.get("from_name"), r.get("to_name"), r.get("source"),
                  r.get("valid_from"), r.get("valid_to"), r.get("confidence"), *((r.get("attributes") or {}).get(a) for a in attrs)]
                 for r in relations))


def graphml(entities: list[dict], relations: list[dict], name: str = "lattice") -> bytes:
    """GraphML with every entity a node and every relation a directed edge. Attributes become string keys."""
    nattrs = sorted({k for e in entities for k in (e.get("attributes") or {})} - {"kind", "name", "sources"})
    eattrs = sorted({k for r in relations for k in (r.get("attributes") or {})} - {"type", "source", "valid_from", "valid_to", "confidence"})
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<graphml xmlns="http://graphml.graphdrawing.org/xmlns" '
           'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
           'xsi:schemaLocation="http://graphml.graphdrawing.org/xmlns http://graphml.graphdrawing.org/xmlns/1.0/graphml.xsd">']
    keys = [("n_kind", "node", "kind", "string"), ("n_name", "node", "name", "string"), ("n_sources", "node", "sources", "string"),
            ("n_records", "node", "records", "int"),
            *((f"n_{i}", "node", k, "string") for i, k in enumerate(nattrs)),
            ("e_type", "edge", "type", "string"), ("e_source", "edge", "source", "string"),
            ("e_valid_from", "edge", "valid_from", "string"), ("e_valid_to", "edge", "valid_to", "string"),
            ("e_confidence", "edge", "confidence", "double"),
            *((f"e_{i}", "edge", k, "string") for i, k in enumerate(eattrs))]
    for kid, for_, nm, typ in keys:
        out.append(f'  <key id="{kid}" for="{for_}" attr.name={quoteattr(nm)} attr.type="{typ}"/>')
    out.append(f'  <graph id={quoteattr(name)} edgedefault="directed">')

    def data(k, v):
        return "" if v is None or v == "" else f'<data key="{k}">{escape(_cell(v))}</data>'
    for e in entities:
        a = e.get("attributes") or {}
        cells = [data("n_kind", e.get("kind")), data("n_name", e.get("name")), data("n_sources", ";".join(e.get("sources") or [])),
                 data("n_records", e.get("records")), *(data(f"n_{i}", a.get(k)) for i, k in enumerate(nattrs))]
        out.append(f'    <node id={quoteattr(e["id"])}>{"".join(cells)}</node>')
    for r in relations:
        a = r.get("attributes") or {}
        cells = [data("e_type", r["type"]), data("e_source", r.get("source")), data("e_valid_from", r.get("valid_from")),
                 data("e_valid_to", r.get("valid_to")), data("e_confidence", r.get("confidence")),
                 *(data(f"e_{i}", a.get(k)) for i, k in enumerate(eattrs))]
        out.append(f'    <edge id="r{r["id"]}" source={quoteattr(r["from_entity"])} target={quoteattr(r["to_entity"])}>{"".join(cells)}</edge>')
    out += ["  </graph>", "</graphml>", ""]
    return "\n".join(out).encode()


def _label(kind: str) -> str:
    """a kind -> a Neo4j label: letters, digits and _, in PascalCase ("pump_station" -> "PumpStation")"""
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", kind or "") if p]
    lab = "".join(p[:1].upper() + p[1:] for p in parts)
    return lab if lab and not lab[0].isdigit() else ("Kind" + lab if lab else "")


def _rel_type(t: str) -> str:
    """a relation type -> Neo4j's UPPER_SNAKE convention ("worksAt", "works-at" -> "WORKS_AT")"""
    t = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", t)
    return re.sub(r"[^A-Za-z0-9]+", "_", t).strip("_").upper() or "RELATED_TO"


def neo4j(entities: list[dict], relations: list[dict]) -> bytes:
    """A zip of nodes.csv and relationships.csv in the header format `neo4j-admin database import` reads.
    Every node is labeled Entity plus its kind; arrays use ; (the tool's default delimiter)."""
    nattrs = sorted({k for e in entities for k in (e.get("attributes") or {})} - {"id", "name", "kind", "sources", "records"})
    nodes = _csv(["id:ID", "name", "kind", "sources:string[]", "records:int", *nattrs, ":LABEL"],
                 ([e["id"], e.get("name"), e.get("kind"), ";".join(e.get("sources") or []), e.get("records"),
                   *((e.get("attributes") or {}).get(k) for k in nattrs), ";".join(x for x in ("Entity", _label(e.get("kind"))) if x)]
                  for e in entities))
    eattrs = sorted({k for r in relations for k in (r.get("attributes") or {})} - {"source", "valid_from", "valid_to", "confidence"})
    rels = _csv([":START_ID", ":END_ID", ":TYPE", "source", "valid_from", "valid_to", "confidence:float", *eattrs],
                ([r["from_entity"], r["to_entity"], _rel_type(r["type"]), r.get("source"), r.get("valid_from"), r.get("valid_to"),
                  r.get("confidence"), *((r.get("attributes") or {}).get(k) for k in eattrs)] for r in relations))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("nodes.csv", nodes)
        z.writestr("relationships.csv", rels)
        z.writestr("README.txt", "neo4j-admin database import full --nodes=nodes.csv --relationships=relationships.csv <database>\n")
    return buf.getvalue()


def render(fmt: str, store, ns: str) -> bytes:
    """the namespace in one of FORMATS (all but json)"""
    if fmt == "crosswalk.csv":
        return crosswalk_csv(store.records(ns, limit=10 ** 9)["records"])
    if fmt in ("entities.csv", "entities.jsonl"):
        ents = store.entities(ns, limit=10 ** 9)["entities"]
        recs = store.records(ns, limit=10 ** 9)["records"]
        return entities_csv(ents, recs) if fmt == "entities.csv" else entities_jsonl(ents, recs)
    g = store.graph(ns)
    if fmt == "relations.csv":
        return relations_csv(g["relations"])
    if fmt == "graphml":
        return graphml(g["entities"], g["relations"], ns)
    if fmt == "neo4j":
        return neo4j(g["entities"], g["relations"])
    raise ValueError(f"format: one of {', '.join(FORMATS)}")
