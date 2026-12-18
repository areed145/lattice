import json

import pytest
from starlette.testclient import TestClient

from lattice import cli, client, config
from lattice.app import create_app
from lattice.store import Store


@pytest.fixture
def store():
    return Store(":memory:")


ONTOLOGY = """
kinds: {person: {}, organization: {}}
relations: {works_at: {from: [person], to: [organization]}}
identifiers:
  email: {match: exact, normalize: [trim, lower], unique: true}
  name:  {match: suggest, normalize: [lower, alnum]}
"""


class Locked:
    """a TestClient that takes one request at a time: the console calls Lattice from several worker threads, and a
    TestClient (unlike a real HTTP session) can hand one thread's response to another"""

    def __init__(self, tc):
        import threading
        self.tc, self.lock = tc, threading.Lock()

    def request(self, *a, **kw):
        with self.lock:
            return self.tc.request(*a, **kw)

    def __getattr__(self, name):
        return getattr(self.tc, name)


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """run(*argv) -> (exit code, stdout, stderr), against a fresh Lattice"""
    monkeypatch.delenv("LATTICE_TOKEN", raising=False)
    monkeypatch.delenv("LATTICE_NAMESPACE", raising=False)
    monkeypatch.setenv("LATTICE_URL", "http://testserver")
    tc = Locked(TestClient(create_app(config.Config(data_dir=str(tmp_path)), Store(":memory:"))))
    monkeypatch.setattr(client.requests, "Session", lambda: tc)

    def go(*argv):
        code = cli.main([str(a) for a in argv])
        out = capsys.readouterr()
        return code, out.out, out.err
    go.tmp = tmp_path
    return go


@pytest.fixture
def loaded(run):
    """a namespace "crm" with an ontology, two sources, a relation and one suggestion"""
    (run.tmp / "ontology.yaml").write_text(ONTOLOGY)
    (run.tmp / "crm.csv").write_text("key,kind,name,id.email,id.name,title\n"
                                     "P-1,person,Ana Trujillo,ana@example.com,Ana Trujillo,Buyer\n"
                                     "C-1,organization,Northwind,,Northwind,\n")
    (run.tmp / "billing.jsonl").write_text(
        json.dumps({"key": "U-5", "kind": "person", "name": "A. Trujillo", "identifiers": {"email": " ANA@example.com"}}) + "\n" +
        json.dumps({"key": "O-9", "kind": "organization", "name": "northwind", "identifiers": {"name": "NORTHWIND"}}) + "\n")
    (run.tmp / "rels.json").write_text(json.dumps({"relations": [{"type": "works_at", "from": "crm:P-1", "to": "crm:C-1"}]}))
    assert run("ontology", "apply", run.tmp / "ontology.yaml", "-n", "crm")[0] == 0
    assert run("-n", "crm", "push", "records", "crm", run.tmp / "crm.csv", "--replace")[0] == 0
    assert run("push", "records", "billing", run.tmp / "billing.jsonl", "-n", "crm")[0] == 0
    assert run("push", "relations", "crm", run.tmp / "rels.json", "-n", "crm", "--replace")[0] == 0
    return run
