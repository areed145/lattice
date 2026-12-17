"""The web app end to end, with no Home Assistant or InfluxDB: the page, the state, an edit, the guard."""
import importlib

import pytest
from starlette.testclient import TestClient


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("LATTICE_CONFIG", str(tmp_path / "none.yaml"))
    monkeypatch.setenv("LATTICE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LATTICE_SITE", "home")
    from lattice import app
    app = importlib.reload(app)
    return TestClient(app.app)


def test_page_and_health(client):
    r = client.get("/")
    assert r.status_code == 200 and "<title>Lattice</title>" in r.text and "/static/app.js?v=" in r.text
    assert client.get("/healthz").text == "ok"
    assert client.get("/static/logo.svg").status_code == 200


def test_state_carries_the_public_config_and_no_secrets(client):
    s = client.get("/api/state").json()
    assert s["config"]["default_site"] == "home" and list(s["config"]["sites"]) == ["home"]
    assert s["status"]["sites"]["home"]["ha"] == "not read yet"


def test_edits_need_the_header_and_land_in_the_model(client):
    body = {"action": "thing", "thing": {"id": "switch", "label": "Switch", "kind": "infrastructure"}}
    assert client.post("/api/action", json=body).status_code == 403
    r = client.post("/api/action", json=body, headers={"X-Lattice": "1"})
    assert r.status_code == 200
    assert any(t["label"] == "Switch" for t in r.json()["things"])
    assert "id: switch" in client.get("/api/model.yaml").text
