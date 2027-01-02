"""Somebody who signed in: who they are, and what they may do. Services go on with their tokens."""
import json
import logging
import re
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from starlette.testclient import TestClient

from lattice import config
from lattice.app import create_app

ISSUER = "https://id.example.net"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SIGN_IN = {"issuer": ISSUER, "audience": ["ops-os"], "roles": {"house": ["edit"]}}
ADMIN = {"Authorization": "Bearer shared"}
RECORDS = {"records": [{"source": "a", "key": k, "kind": "pump", "name": k} for k in ("p1", "p2")]}


def signed(*groups, name="bea", key=KEY, **over):
    t = int(time.time())
    claims = {"iss": ISSUER, "aud": "ops-os", "sub": name, "iat": t, "exp": t + 3600, "preferred_username": name,
              "groups": list(groups)} | over
    return {"Authorization": "Bearer " + jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})}


class Provider:
    down = False

    def __call__(self, url):
        if self.down:
            raise ConnectionError("down")
        if url.endswith("/openid-configuration"):
            return {"issuer": ISSUER, "jwks_uri": f"{ISSUER}/jwks.json"}
        return {"keys": [json.loads(RSAAlgorithm.to_jwk(KEY.public_key())) | {"kid": "k1"}]}


@pytest.fixture
def provider():
    return Provider()


def client(tmp_path, monkeypatch, provider, **doc):
    monkeypatch.setenv("LATTICE_TOKEN", "shared")
    cfg = config.parse({"data_dir": str(tmp_path), "console": {"on": False}} | doc)
    return TestClient(create_app(cfg, ask_provider=provider))


@pytest.fixture
def api(tmp_path, monkeypatch, provider):
    c = client(tmp_path, monkeypatch, provider, sign_in=SIGN_IN)
    assert c.post("/api/ns/plant/records", headers=ADMIN, json=RECORDS).status_code == 200
    return c


def every_route(c):
    for r in c.app.routes:
        if r.path.startswith("/api/ns/"):
            for way in sorted(r.methods - {"HEAD"}):
                yield way, re.sub(r"\{(\w+)(:\w+)?\}", lambda m: "plant" if m[1] == "ns" else "1", r.path)


def test_nobody_gets_in_without_a_good_token(api):
    late = int(time.time()) - 600
    for way, path in every_route(api):
        for bad in ({}, {"Authorization": "Bearer made-up"}, signed("house", key=OTHER), signed("house", aud="x"),
                    signed("house", exp=late)):
            assert api.request(way, path, headers=bad, **({} if way in ("GET", "DELETE") else {"json": {}})).status_code == 401, (way, path)
    assert api.get("/api/").json()["namespaces"] == []


def test_whoever_signed_in_reads_and_changes_nothing(api):
    for way, path in every_route(api):
        code = api.request(way, path, headers=signed("guests"), **({} if way in ("GET", "DELETE") else {"json": {}})).status_code
        assert (code == 403) == (way != "GET"), (way, path, code)
    root = api.get("/api/", headers=signed()).json()
    assert root["you"] == {"name": "bea", "admin": False, "signed_in": True} and len(root["namespaces"]) == 1


def test_a_group_changes_things_as_themselves(api):
    a, b = (e["id"] for e in api.get("/api/ns/plant/entities", headers=signed()).json()["entities"])
    same = {"a": a, "b": b, "same": False}
    assert api.post("/api/ns/plant/decisions", headers=signed("house"), json=same | {"by": "adam"}).status_code == 403
    assert api.post("/api/ns/plant/decisions", headers=signed("house"), json=same).status_code == 200
    assert [d["by"] for d in api.get("/api/ns/plant/decisions", headers=ADMIN).json()["decisions"]] == ["bea"]


def test_the_token_goes_on_with_the_provider_down(api, provider):
    provider.down = True
    assert api.get("/api/ns/plant/entities", headers=signed()).status_code == 503
    assert api.get("/api/ns/plant/entities", headers=ADMIN).status_code == 200


@pytest.mark.parametrize("doc", [
    {"sign_in": {"issuer": ISSUER}}, {"sign_in": SIGN_IN | {"roles": {"house": ["everything"]}}},
    {"sign_in": SIGN_IN | {"audience": "ops-os"}}, {"sign_in": SIGN_IN, "auth": {"protect_reads": False}}])
def test_a_wrong_sign_in_is_an_error(doc):
    with pytest.raises(ValueError, match="sign_in"):
        config.parse(doc)


def test_the_client_id_can_come_from_the_environment(monkeypatch):
    doc = {"sign_in": SIGN_IN | {"audience": ["${OPS_OS_CLIENT_ID}"]}}
    monkeypatch.delenv("OPS_OS_CLIENT_ID", raising=False)
    with pytest.raises(ValueError, match="OPS_OS_CLIENT_ID"):
        config.parse(doc)
    monkeypatch.setenv("OPS_OS_CLIENT_ID", "ops-os")
    assert config.parse(doc).sign_in.audience == ["ops-os"]


def test_it_needs_a_token_beside_it(tmp_path, monkeypatch):
    monkeypatch.delenv("LATTICE_TOKEN", raising=False)
    path = tmp_path / "c.yaml"
    path.write_text(json.dumps({"sign_in": SIGN_IN}))
    with pytest.raises(ValueError, match="sign_in"):
        config.load(str(path))


def test_the_log_names_who_reads_without_a_token(tmp_path, monkeypatch, provider, caplog):
    c = client(tmp_path, monkeypatch, provider)
    c.post("/api/ns/plant/records", headers=ADMIN, json=RECORDS)
    with caplog.at_level(logging.WARNING, "lattice"):
        c.get("/api/ns/plant/entities", headers=ADMIN)
        assert not caplog.records
        for _ in range(3):
            assert c.get("/api/ns/plant/entities", headers={"User-Agent": "simulator"}).status_code == 200
    assert len(caplog.records) == 1 and "simulator" in caplog.text and "/api/ns/plant/entities" in caplog.text
