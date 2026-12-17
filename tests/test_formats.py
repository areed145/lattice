"""Exports in other tools' formats: each one from a small namespace, read back the way those tools would."""
import csv
import io
import json
import xml.etree.ElementTree as ET
import zipfile

import pytest
from starlette.testclient import TestClient

from lattice import config, formats
from lattice.app import create_app
from lattice.store import Store

G = "{http://graphml.graphdrawing.org/xmlns}"


@pytest.fixture
def store():
    s = Store(":memory:")
    s.set_ontology("a", {"identifiers": {"serial": {"normalize": ["upper", "alnum"]}}})
    s.put_records("a", [{"key": "1", "kind": "pump_station", "name": "Pump <1> & co", "identifiers": {"serial": "sn-1"},
                         "attributes": {"maker": "Acme", "rating": 55, "tags": ["x", "y"]}},
                        {"key": "2", "kind": "site", "name": "North"}], source="erp")
    s.put_records("a", [{"key": "P1", "kind": "pump_station", "identifiers": {"serial": "SN1"}, "attributes": {"maker": "ACME"}}], source="cmms")
    s.put_relations("a", [{"type": "locatedIn", "from": "erp:1", "to": "erp:2", "valid_from": "2024-01-01", "attributes": {"note": "a,b"}}],
                    source="erp")
    return s


def _rows(b: bytes) -> list[dict]:
    return list(csv.DictReader(io.StringIO(b.decode())))


def test_crosswalk(store):
    rows = _rows(formats.render("crosswalk.csv", store, "a"))
    assert {(r["source"], r["key"]) for r in rows} == {("erp", "1"), ("erp", "2"), ("cmms", "P1")}
    by = {r["key"]: r["entity"] for r in rows}
    assert by["1"] == by["P1"] != by["2"]


def test_entities_csv_and_jsonl(store):
    rows = {r["name"]: r for r in _rows(formats.render("entities.csv", store, "a"))}
    pump = rows["Pump <1> & co"]
    assert pump["sources"] == "cmms | erp" and pump["records"] == "2" and set(pump["id.serial"].split(" | ")) == {"sn-1", "SN1"}
    assert pump["rating"] == "55" and json.loads(pump["tags"]) == ["x", "y"] and rows["North"]["maker"] == ""
    lines = [json.loads(ln) for ln in formats.render("entities.jsonl", store, "a").decode().splitlines()]
    p = next(x for x in lines if x["records"] == 2)
    assert sorted(p["identifiers"]["serial"]) == ["SN1", "sn-1"] and p["attributes"]["rating"] == 55 and p["conflicts"] == ["maker"]


def test_relations_csv(store):
    (r,) = _rows(formats.render("relations.csv", store, "a"))
    assert r["type"] == "locatedIn" and r["from_name"] == "Pump <1> & co" and r["to_name"] == "North" and r["note"] == "a,b"


def test_graphml_is_valid_and_escaped(store):
    root = ET.fromstring(formats.render("graphml", store, "a"))
    keys = {k.get("id"): k.get("attr.name") for k in root.iter(G + "key")}
    nodes = {n.get("id"): {keys[d.get("key")]: d.text for d in n} for n in root.iter(G + "node")}
    (edge,) = root.iter(G + "edge")
    assert len(nodes) == 2 and {"Pump <1> & co", "North"} == {n["name"] for n in nodes.values()}
    assert edge.get("source") in nodes and edge.get("target") in nodes
    assert {keys[d.get("key")]: d.text for d in edge}["type"] == "locatedIn"


def test_neo4j_headers_labels_and_types(store):
    z = zipfile.ZipFile(io.BytesIO(formats.render("neo4j", store, "a")))
    assert set(z.namelist()) == {"nodes.csv", "relationships.csv", "README.txt"}
    nodes = _rows(z.read("nodes.csv"))
    assert list(nodes[0])[:5] == ["id:ID", "name", "kind", "sources:string[]", "records:int"] and list(nodes[0])[-1] == ":LABEL"
    assert {n[":LABEL"] for n in nodes} == {"Entity;PumpStation", "Entity;Site"}
    (rel,) = _rows(z.read("relationships.csv"))
    assert rel[":TYPE"] == "LOCATED_IN" and {rel[":START_ID"], rel[":END_ID"]} == {n["id:ID"] for n in nodes}


def test_names():
    assert formats._label("pump station") == "PumpStation" and formats._label("") == "" and formats._label("3d") == "Kind3d"
    assert formats._rel_type("works-at") == "WORKS_AT" and formats._rel_type("partOf") == "PART_OF"


def test_over_http(store, tmp_path):
    c = TestClient(create_app(config.Config(data_dir=str(tmp_path)), store))
    r = c.get("/api/ns/a/export", params={"format": "graphml"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/graphml+xml")
    assert 'filename="a-graphml.graphml"' in r.headers["content-disposition"]
    assert c.get("/api/ns/a/export").json()["namespace"] == "a"
    assert c.get("/api/ns/a/export", params={"format": "xml"}).status_code == 400
    assert c.get("/api/ns/nope/export", params={"format": "entities.csv"}).status_code == 404
