"""The HTTP API end to end, and the Python client against it."""
import pytest
from starlette.testclient import TestClient

from lattice import config
from lattice.app import create_app
from lattice.client import Lattice, LatticeError
from lattice.store import Store


@pytest.fixture
def make(tmp_path, monkeypatch):
    def build(token=None, **cfg):
        if token:
            monkeypatch.setenv("LATTICE_TOKEN", token)
        else:
            monkeypatch.delenv("LATTICE_TOKEN", raising=False)
        return TestClient(create_app(config.Config(data_dir=str(tmp_path), **cfg), Store(":memory:")))
    return build


def test_page_health_and_root(make):
    c = make()
    r = c.get("/")
    assert r.status_code == 200 and "<title>Lattice</title>" in r.text and "/static/app.js?v=" in r.text
    assert c.get("/healthz").text == "ok" and c.get("/static/logo.svg").status_code == 200
    assert c.get("/api/").json()["namespaces"] == []


def test_push_resolve_and_read_back(make):
    c = make()
    assert c.put("/api/ns/crm/ontology", json={"identifiers": {"email": {"normalize": ["trim", "lower"]}}}).status_code == 200
    r = c.post("/api/ns/crm/records", json={"source": "crm", "records": [
        {"key": "P/1", "kind": "person", "name": "Ana Trujillo", "identifiers": {"email": "Ana@Example.com"}},
        {"key": "C-100", "kind": "organization", "name": "Northwind"}]})
    assert r.status_code == 200 and r.json()["added"] == 2
    c.post("/api/ns/crm/records", json={"source": "billing", "records": [{"key": "1", "identifiers": {"email": "ana@example.com"}}]})
    c.post("/api/ns/crm/relations", json={"source": "crm", "relations": [{"type": "works_at", "from": "email=ANA@example.com", "to": "crm:C-100"}]})
    eid = c.get("/api/ns/crm/lookup", params={"ref": "billing:1"}).json()["entities"][0]
    assert c.get("/api/ns/crm/lookup", params={"scheme": "email", "value": " ana@EXAMPLE.com"}).json()["entities"] == [eid]
    assert c.post("/api/ns/crm/lookup", json={"refs": ["crm:P/1", "crm:nope"]}).json()["entities"] == {"crm:P/1": eid, "crm:nope": None}
    e = c.get(f"/api/ns/crm/entities/{eid}").json()
    assert e["name"] == "Ana Trujillo" and e["sources"] == ["billing", "crm"] and e["relations_total"] == 1
    assert c.get("/api/ns/crm/records/crm/P/1").json()["entity"] == eid
    assert c.get("/api/ns/crm/entities", params={"q": "trujil"}).json()["total"] == 1
    g = c.get("/api/ns/crm/graph").json()
    assert len(g["entities"]) == 2 and len(g["relations"]) == 1
    info = c.get("/api/ns/crm").json()
    assert info["records"] == 3 and info["entities"] == 2 and [s["source"] for s in info["sources"]] == ["billing", "crm"]
    assert "email:" in c.get("/api/ns/crm/ontology", params={"format": "yaml"}).text


def test_review_flow_over_http(make):
    c = make()
    c.put("/api/ns/h/ontology", json={"identifiers": {"name": {"match": "suggest", "normalize": ["lower", "alnum"]}}})
    c.post("/api/ns/h/records", json={"source": "a", "records": [{"key": "1", "name": "TV", "identifiers": {"name": "TV"}}]})
    c.post("/api/ns/h/records", json={"source": "b", "records": [{"key": "1", "name": "tv", "identifiers": {"name": "tv"}}]})
    s = c.get("/api/ns/h/suggestions").json()["suggestions"]
    assert len(s) == 1
    d = c.post("/api/ns/h/decisions", json={"a": s[0]["a"], "b": s[0]["b"], "same": True}).json()
    assert c.get("/api/ns/h/entities").json()["total"] == 1
    assert c.delete(f"/api/ns/h/decisions/{d['id']}").status_code == 200
    assert c.get("/api/ns/h/entities").json()["total"] == 2
    assert c.put(f"/api/ns/h/entities/{s[0]['a']}/overrides", json={"fields": {"name": "Living room TV"}}).json()["name"] == "Living room TV"
    assert any(e["type"] == "merge" for e in c.get("/api/ns/h/events").json()["events"])


def test_errors_are_json_with_a_message(make):
    c = make()
    assert c.get("/api/ns/nope/entities").status_code == 404
    r = c.post("/api/ns/h/records", json={"records": [{"key": "1"}]})
    assert r.status_code == 400 and "source" in r.json()["error"]
    assert c.post("/api/ns/h/records", content="key=1", headers={"content-type": "application/x-www-form-urlencoded"}).status_code == 415
    assert c.put("/api/ns/h/ontology", content="identifiers: {x: {match: exact}}", headers={"content-type": "application/yaml"}).status_code == 200


def test_a_token_guards_writes(make):
    c = make(token="s3cret")
    assert c.post("/api/ns/h/records", json={"source": "a", "records": [{"key": "1"}]}).status_code == 401
    ok = c.post("/api/ns/h/records", json={"source": "a", "records": [{"key": "1"}]}, headers={"Authorization": "Bearer s3cret"})
    assert ok.status_code == 200 and c.get("/api/ns/h/entities").status_code == 200


def test_ontology_files_from_the_config_are_applied_at_start(tmp_path, make):
    f = tmp_path / "plant.yaml"
    f.write_text("kinds: {tag: {label: Tag}}\n")
    c = make(namespaces={"plant": {"ontology_file": str(f)}})
    assert c.get("/api/ns/plant/ontology").json() == {"kinds": {"tag": {"label": "Tag"}}}


def test_the_python_client(make):
    c = make(token="t")
    lt = Lattice("http://testserver", "plant", token="t", session=c, timeout=None)
    lt.put_ontology({"identifiers": {"serial": {"normalize": ["upper"], "unique": True}}})
    lt.put_records("sap", [{"key": "EQ-1", "kind": "equipment", "identifiers": {"serial": "sn1"}}])
    lt.put_records("maximo", [{"key": "A/1", "kind": "equipment", "identifiers": {"serial": "SN1"}}])
    eid = lt.lookup("serial=SN1")
    assert eid and lt.lookup("maximo:A/1") == eid
    assert lt.entity(eid)["records"] == 2
    assert lt.delete_record("maximo", "A/1")["removed"] == 1
    with pytest.raises(LatticeError) as e:
        lt.entity("lt-zzzzzzzz")
    assert e.value.status == 404


def test_config_parse():
    cfg = config.parse({"ui": {"title": "Graph", "entity_links": {"crm": {"label": "CRM", "url": "https://crm/{name}"}}},
                        "namespaces": {"crm": {}}, "auth": {"token_env": "X"}})
    assert cfg.ui.title == "Graph" and cfg.token_env == "X" and cfg.public()["entity_links"]["crm"]["label"] == "CRM"
    with pytest.raises(ValueError, match="unknown key colour"):
        config.parse({"colour": "blue"})
