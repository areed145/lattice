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
    r = c.get("/web")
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


def test_a_split_over_http_is_one_decision(make):
    c = make()
    for s in "abc":
        c.post("/api/ns/crm/records", json={"source": s, "records": [{"key": "1", "name": s, "identifiers": {"domain": "one.example"}}]})
    first = c.get("/api/ns/crm/lookup?ref=a:1").json()["entities"][0]
    r = c.post(f"/api/ns/crm/entities/{first}/split", json={"record": "a:1", "by": "ana"}).json()
    assert r["record"] == "a:1" and len(r["rest"]) == 1 and r["entity"] not in r["rest"]
    assert [m["ref"] for m in c.get(f"/api/ns/crm/entities/{r['rest'][0]}").json()["members"]] == ["b:1", "c:1"]
    assert {d["split"] for d in c.get("/api/ns/crm/decisions").json()["decisions"]} == {r["id"]}
    bad = c.post(f"/api/ns/crm/entities/{r['entity']}/split", json={"record": "b:1"})
    assert bad.status_code == 400 and "isn't one of" in bad.json()["error"]
    undone = c.delete(f"/api/ns/crm/decisions/{r['id']}").json()
    assert undone["removed"] == 2 and undone["split"] == r["id"]
    assert not c.get("/api/ns/crm/decisions").json()["decisions"]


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


@pytest.fixture
def shared(tmp_path, monkeypatch):
    """one Lattice for two projects: each client's token reaches only its own namespaces"""
    monkeypatch.setenv("LATTICE_TOKEN", "admin")
    monkeypatch.setenv("CRM_TOKEN", "crm-secret")
    monkeypatch.setenv("FUZER_TOKEN", "fuzer-secret")
    monkeypatch.setenv("DASH_TOKEN", "dash-secret")
    cfg = config.parse({"data_dir": str(tmp_path), "auth": {"clients": {
        "crm": {"token_env": "CRM_TOKEN", "namespaces": ["crm"]},
        "fuzer": {"token_env": "FUZER_TOKEN", "namespaces": ["plant", "plant-*"]},
        "dashboards": {"token_env": "DASH_TOKEN", "namespaces": ["crm"], "access": "read"}}}})
    return TestClient(create_app(cfg, Store(":memory:")))


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


def rec(source):
    return {"source": source, "records": [{"key": "1", "name": "one"}]}


def test_each_client_writes_only_its_own_namespaces(shared):
    c = shared
    assert c.post("/api/ns/crm/records", json=rec("crm"), headers=bearer("crm-secret")).status_code == 200
    assert c.post("/api/ns/plant/records", json=rec("sap"), headers=bearer("fuzer-secret")).status_code == 200
    assert c.post("/api/ns/plant-east/records", json=rec("sap"), headers=bearer("fuzer-secret")).status_code == 200
    r = c.post("/api/ns/plant/records", json=rec("crm"), headers=bearer("crm-secret"))
    assert r.status_code == 403 and "plant" in r.json()["error"]
    assert c.put("/api/ns/crm/ontology", json={}, headers=bearer("fuzer-secret")).status_code == 403
    assert c.delete("/api/ns/crm/records/crm/1", headers=bearer("fuzer-secret")).status_code == 403
    assert c.post("/api/ns/crm/records", json=rec("x"), headers=bearer("dash-secret")).status_code == 403   # read only
    assert c.post("/api/ns/crm/records", json=rec("x")).status_code == 401
    assert c.post("/api/ns/crm/records", json=rec("x"), headers=bearer("wrong")).status_code == 401
    assert c.post("/api/ns/anything/records", json=rec("x"), headers=bearer("admin")).status_code == 200


def test_reads_are_scoped_too_when_clients_are_set(shared):
    c = shared
    c.post("/api/ns/crm/records", json=rec("crm"), headers=bearer("crm-secret"))
    c.post("/api/ns/plant/records", json=rec("sap"), headers=bearer("fuzer-secret"))
    assert c.get("/api/ns/crm/entities").status_code == 401
    assert c.get("/api/ns/crm/entities", headers=bearer("dash-secret")).status_code == 200
    assert c.get("/api/ns/plant/entities", headers=bearer("dash-secret")).status_code == 403
    names = lambda t: [n["name"] for n in c.get("/api/", headers=bearer(t) if t else {}).json()["namespaces"]]
    assert names(None) == [] and names("crm-secret") == ["crm"] and names("fuzer-secret") == ["plant"]
    assert names("admin") == ["crm", "plant"]
    root = c.get("/api/", headers=bearer("dash-secret")).json()
    assert root["you"] == {"name": "dashboards", "admin": False} and root["config"]["protect_reads"] is True


def test_client_config_is_checked():
    with pytest.raises(ValueError, match="namespaces"):
        config.parse({"auth": {"clients": {"a": {"token_env": "A"}}}})
    with pytest.raises(ValueError, match="access"):
        config.parse({"auth": {"clients": {"a": {"namespaces": ["x"], "access": "admin"}}}})
    with pytest.raises(ValueError, match="already"):
        config.parse({"auth": {"clients": {"a": {"namespaces": ["x"], "token_env": "LATTICE_TOKEN"}}}})
    cfg = config.parse({"auth": {"clients": {"home-lab": {"namespaces": ["homelab"]}}, "protect_reads": False}})
    assert cfg.clients[0].token_env == "LATTICE_HOME_LAB_TOKEN" and cfg.clients[0].access == "write" and not cfg.reads_protected


ASKS_FOR_A_TOKEN = [
    "auth: {token_env: LATTICE_TOKEN, protect_reads: true}",
    "auth: {protect_reads: true}",
    "auth: {clients: {crm: {token_env: CRM_TOKEN, namespaces: [crm]}}}",
    "auth: {protect_reads: false, clients: {crm: {token_env: CRM_TOKEN, namespaces: [crm]}}}",
]


@pytest.mark.parametrize("value", ["", None])
@pytest.mark.parametrize("text", ASKS_FOR_A_TOKEN)
def test_a_file_that_asks_for_a_token_does_not_start_without_one(tmp_path, monkeypatch, text, value):
    f = tmp_path / "config.yaml"
    f.write_text(text)
    for name in ("LATTICE_TOKEN", "CRM_TOKEN"):
        monkeypatch.delenv(name, raising=False) if value is None else monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match="LATTICE_TOKEN") as e:
        config.load(str(f))
    assert ("CRM_TOKEN" in str(e.value)) == ("CRM_TOKEN" in text)
    monkeypatch.setenv("LATTICE_TOKEN", "admin")
    assert config.load(str(f)).auth_on


def test_one_token_is_enough_to_start(tmp_path, monkeypatch):
    """a client whose variable is still blank just can't get in"""
    f = tmp_path / "config.yaml"
    f.write_text("auth: {clients: {crm: {token_env: CRM_TOKEN, namespaces: [crm]}, new: {token_env: NEW_TOKEN, namespaces: [new]}}}")
    monkeypatch.setenv("LATTICE_TOKEN", "")
    monkeypatch.setenv("CRM_TOKEN", "crm-secret")
    monkeypatch.setenv("NEW_TOKEN", "")
    cfg = config.load(str(f))
    assert not cfg.can(cfg.who(""), "new", "read") and not cfg.can(cfg.who("Bearer "), "new", "write")
    assert cfg.can(cfg.who("Bearer crm-secret"), "crm", "write")


@pytest.mark.parametrize("value", ["", None])
@pytest.mark.parametrize("text", ["", "auth: {token_env: LATTICE_TOKEN}", "auth: {protect_reads: false}", "auth: {clients: {}}"])
def test_a_file_that_asks_for_no_token_still_runs_open(tmp_path, monkeypatch, text, value):
    f = tmp_path / "config.yaml"
    f.write_text(text)
    monkeypatch.delenv("LATTICE_TOKEN", raising=False) if value is None else monkeypatch.setenv("LATTICE_TOKEN", value)
    cfg = config.load(str(f))
    assert not cfg.auth_on and cfg.can(cfg.who(""), "crm", "write")


@pytest.mark.parametrize("how", ["--config", "LATTICE_CONFIG"])
def test_a_named_config_file_that_is_not_there_is_an_error(tmp_path, monkeypatch, how):
    """a mistyped path used to be ignored, which left Lattice open when the file was what protected it"""
    monkeypatch.delenv("LATTICE_TOKEN", raising=False)
    gone = str(tmp_path / "confg.yaml")
    monkeypatch.setenv("LATTICE_CONFIG", gone if how == "LATTICE_CONFIG" else "")
    with pytest.raises(ValueError, match="confg.yaml") as e:
        config.load(gone if how == "--config" else None)
    assert how in str(e.value)


def test_an_empty_config_option_is_an_error(monkeypatch):
    """--config "$CONF" with CONF unset"""
    monkeypatch.delenv("LATTICE_CONFIG", raising=False)
    with pytest.raises(ValueError, match="--config"):
        config.load("")


@pytest.mark.parametrize("value", ["", None])
def test_no_config_file_named_runs_from_the_environment(tmp_path, monkeypatch, value):
    monkeypatch.delenv("LATTICE_CONFIG", raising=False) if value is None else monkeypatch.setenv("LATTICE_CONFIG", value)
    monkeypatch.setattr(config, "DEFAULT_PATH", str(tmp_path / "config.yaml"))
    monkeypatch.setenv("LATTICE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LATTICE_TOKEN", "admin")
    cfg = config.load()
    assert cfg.data_dir == str(tmp_path) and cfg.auth_on
    (tmp_path / "config.yaml").write_text("ui: {title: Ours}")      # the default file is read when it is there
    assert config.load().ui.title == "Ours"


def test_a_slow_store_call_does_not_stop_the_server(tmp_path):
    """the store runs in a worker thread: while one request works, health checks and the page still answer"""
    import asyncio
    import time

    import httpx
    store = Store(str(tmp_path / "l.db"))
    app = create_app(config.Config(data_dir=str(tmp_path)), store)
    real = store.entities

    def slow(*a, **kw):
        time.sleep(1.0)
        return real(*a, **kw)
    store.entities = slow
    store.ensure_ns("crm")

    async def go():
        done = {}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            async def call(name, url):
                r = await c.get(url)
                done[name] = (time.monotonic(), r.status_code)
            await asyncio.gather(call("slow", "/api/ns/crm/entities"),
                                 call("health", "/healthz"), call("page", "/web"))
        return done
    done = asyncio.run(go())
    assert done["health"][1] == done["page"][1] == done["slow"][1] == 200
    assert done["health"][0] < done["slow"][0] and done["page"][0] < done["slow"][0]


def test_the_root_is_the_console_and_asks_for_the_token(make):
    c = make(token="s3cret")
    page = c.get("/").text
    assert "terminal/static/js/textual.js" in page and "{{" not in page
    assert c.get("/terminal/static/js/textual.js").status_code == 200
    assert c.get("/terminal/session").status_code == 401
    assert c.post("/terminal/session", json={"token": "wrong"}).status_code == 401
    assert c.post("/terminal/session", json={"token": "s3cret"}).status_code == 200
    assert c.get("/terminal/session").status_code == 200
    assert c.post("/api/ns/crm/decisions", json={}).status_code == 401      # the cookie opens the console, not the API


def test_the_console_can_be_open_or_off(make):
    c = make(token="s3cret", console=config.Console(sign_in=False))
    assert c.get("/terminal/session").status_code == 200
    assert c.post("/api/ns/crm/decisions", json={}).status_code == 401
    c = make(console=config.Console(on=False))
    r = c.get("/")
    assert r.url.path == "/web" and "<title>Lattice</title>" in r.text and c.get("/terminal/session").status_code == 404


def test_console_settings(monkeypatch):
    con = config.parse({"console": {"on": False, "limit": 3}}).console
    assert (con.on, con.sign_in, con.limit) == (False, True, 3)
    for bad in ({"limit": 0}, {"limit": "3"}, {"sign_in": "no"}, {"colour": 1}, [], "on"):
        with pytest.raises(ValueError, match="console"):
            config.parse({"console": bad})
    monkeypatch.setenv("LATTICE_CONSOLE_SIGN_IN", "false")
    assert config.parse({"console": {"sign_in": True}}).console.sign_in is False
    assert config.from_env().console.sign_in is False
    monkeypatch.setenv("LATTICE_CONSOLE_SIGN_IN", "nope")
    with pytest.raises(ValueError, match="LATTICE_CONSOLE_SIGN_IN"):
        config.from_env()


def test_what_words_on_a_drawing_could_mean(make):
    c = make()
    c.put("/api/ns/field/ontology", json={"kinds": {"pump": {"class": "equipment"}, "well": {"class": "equipment"}, "tag": {"class": "reading"},
                                                    "tank": {"class": "equipment"}},
                                          "identifiers": {"element": {"unique": True}}})
    c.post("/api/ns/field/records", json={"source": "register", "records": [
        {"key": "1", "kind": "pump", "name": "SWD-P", "identifiers": {"element": "north/SWD-P"}, "attributes": {"description": "Disposal pump"}},
        {"key": "2", "kind": "well", "name": "W-101", "identifiers": {"element": "north/W-101"}},
        {"key": "3", "kind": "well", "name": "W-101", "identifiers": {"element": "south/W-101"}},
        {"key": "4", "kind": "tag", "name": "W-101.flow", "identifiers": {"element": "north/W-101.flow"}},
        {"key": "5", "kind": "tank", "name": "SWD", "identifiers": {"element": "north/SWD"},
         "attributes": {"description": "Tank ahead of the disposal pump"}}]})

    def match(text, **more):
        said = c.get("/api/ns/field/match", params={"text": text, "scheme": "element", "prefix": "north/", **more})
        assert said.status_code == 200
        return said.json()["things"]

    [exact, *_] = match("w-101")
    assert exact["name"] == "W-101" and exact["score"] == 1 and exact["why"] == "it is called W-101"
    assert [t["name"] for t in match("W 1O1", **{"class": "equipment"})] == ["W-101"]  # the south's is out, and so is the reading
    assert match("W 1O1")[0]["why"] == "written another way, it is W-101"
    pump, tank = match("DISPOSAL PUMP")  # both are described with those words, and one of them is a pump
    assert (pump["name"], tank["name"]) == ("SWD-P", "SWD") and tank["score"] < pump["score"] < 0.95
    assert pump["why"] == "it is described with disposal, pump and it is one"
    assert match("Kitchen") == [] and match("--") == []
    assert len(c.get("/api/ns/field/match", params={"text": "W-101"}).json()["things"]) == 3  # everywhere
    assert c.get("/api/ns/field/match").status_code == 400
    assert c.get("/api/ns/field/match", params={"text": "x", "class": "thing"}).status_code == 400
    assert c.get("/api/ns/field").json()["entities"] == 5  # nothing was made or joined
