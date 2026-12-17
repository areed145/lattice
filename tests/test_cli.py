"""The lattice command against the real app, in process: each subcommand, its --json, and its exit codes."""
import json

import pytest
from starlette.testclient import TestClient

from lattice import cli, client, config
from lattice.app import create_app
from lattice.store import Store

pytestmark = pytest.mark.filterwarnings("ignore:You should not use the 'timeout'")   # TestClient, on the client's timeout

ONTOLOGY = """
kinds: {person: {}, organization: {}}
relations: {works_at: {from: [person], to: [organization]}}
identifiers:
  email: {match: exact, normalize: [trim, lower], unique: true}
  name:  {match: suggest, normalize: [lower, alnum]}
"""


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """run(*argv) -> (exit code, stdout, stderr), against a fresh Lattice"""
    monkeypatch.delenv("LATTICE_TOKEN", raising=False)
    monkeypatch.delenv("LATTICE_NAMESPACE", raising=False)
    monkeypatch.setenv("LATTICE_URL", "http://testserver")
    tc = TestClient(create_app(config.Config(data_dir=str(tmp_path)), Store(":memory:")))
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


def test_read_rows_csv_columns(tmp_path):
    p = tmp_path / "r.csv"
    p.write_text("key,kind,id.serial,attr.model,site,empty\nA1,pump,SN1,X,north,\n")
    assert cli.read_rows(str(p), "records") == [{"key": "A1", "kind": "pump", "identifiers": {"serial": "SN1"},
                                                 "attributes": {"model": "X", "site": "north"}}]
    p = tmp_path / "rel.csv"
    p.write_text("type,from,to,confidence\nfeeds,a:1,b:2,0.5\n")
    assert cli.read_rows(str(p), "relations") == [{"type": "feeds", "from": "a:1", "to": "b:2", "confidence": 0.5}]


def test_push_and_find(loaded):
    code, out, _ = loaded("find", "-n", "crm")
    assert code == 0 and "Ana Trujillo" in out and "3 of 3" in out
    code, out, _ = loaded("find", "trujillo", "-n", "crm", "--json")
    res = json.loads(out)
    assert res["total"] == 1 and res["entities"][0]["sources"] == ["billing", "crm"]


def test_the_only_namespace_is_the_default(loaded):
    assert loaded("find")[0] == 0
    loaded("ontology", "apply", loaded.tmp / "ontology.yaml", "-n", "other")
    code, _, err = loaded("find")
    assert code == 2 and "which namespace" in err and "crm, other" in err


def test_status(loaded):
    code, out, _ = loaded("status")
    assert code == 0 and "crm" in out and "open to anyone" in out
    s = json.loads(loaded("status", "--json")[1])
    assert s["namespaces"][0]["entities"] == 3 and s["namespaces"][0]["suggestions"] == 1


def test_show_and_neighbors_take_any_reference(loaded):
    code, out, _ = loaded("show", "email=ana@example.com")
    assert code == 0 and "Ana Trujillo" in out and "billing:U-5" in out and "works_at" in out
    eid = json.loads(loaded("show", "crm:P-1", "--json")[1])["id"]
    assert json.loads(loaded("show", eid, "--json")[1])["id"] == eid
    nb = json.loads(loaded("neighbors", "crm:P-1", "--json")[1])
    assert {e["name"] for e in nb["entities"]} == {"Ana Trujillo", "Northwind"}
    code, _, err = loaded("show", "crm:nope")
    assert code == 1 and "names no entity" in err


def test_replace_guard(loaded):
    empty = loaded.tmp / "empty.json"
    empty.write_text("[]")
    code, _, err = loaded("push", "records", "crm", empty, "--replace")
    assert code == 2 and "would remove every one" in err
    one = loaded.tmp / "one.csv"
    one.write_text("key,kind,name\nX,person,X\n")
    loaded("push", "records", "big", one)
    five = loaded.tmp / "five.csv"
    five.write_text("key\n" + "\n".join(f"K{i}" for i in range(5)) + "\n")
    loaded("push", "records", "big", five, "--replace")
    code, _, err = loaded("push", "records", "big", one, "--replace")
    assert code == 2 and "would remove 4" in err
    assert loaded("push", "records", "big", one, "--replace", "--force")[0] == 0


def test_removed_records_retire_their_entity(loaded):
    one = loaded.tmp / "one.csv"
    one.write_text("key,kind,name,id.email\nP-1,person,Ana Trujillo,ana@example.com\n")
    before = json.loads(loaded("show", "crm:C-1", "--json")[1])["id"]
    loaded("push", "records", "crm", one, "--replace", "--force")
    after = {e["id"] for e in json.loads(loaded("find", "--json")[1])["entities"]}
    assert len(after) == 2 and before not in after          # Northwind's only record is gone, so its entity retires
    assert any(e["type"] == "retire" for e in map(json.loads, loaded("events", "--json")[1].splitlines()))


def test_ontology_show_and_check(loaded):
    code, out, _ = loaded("ontology", "show")
    assert code == 0 and "email:" in out
    assert loaded("ontology", "check")[0] == 0
    strict = loaded.tmp / "strict.yaml"
    strict.write_text("strict: true\nkinds: {person: {}}\nidentifiers: {email: {match: exact}}\n")
    code, out, _ = loaded("ontology", "check", strict)
    assert code == 1 and "organization is used but not declared" in out and "strict will refuse" in out
    res = json.loads(loaded("ontology", "check", strict, "--json")[1])
    assert res["before"]["suggestions"] == 1 and res["after"]["suggestions"] == 0
    assert json.loads(loaded("status", "--json")[1])["namespaces"][0]["suggestions"] == 1   # nothing changed
    bad = loaded.tmp / "bad.yaml"
    bad.write_text("kinds: 3\n")
    code, _, err = loaded("ontology", "check", bad)
    assert code == 1 and "isn't valid" in err


def test_same_different_and_undo(loaded):
    s = json.loads(loaded("suggestions", "--json")[1])
    assert len(s) == 1
    code, out, _ = loaded("same", "crm:C-1", "billing:O-9", "--by", "me", "--why", "checked")
    assert code == 0 and "one thing" in out
    assert json.loads(loaded("suggestions", "--json")[1]) == []
    ds = json.loads(loaded("decisions", "--json")[1])
    assert ds[0]["by"] == "me" and ds[0]["why"] == "checked"
    assert loaded("decisions", "undo", ds[0]["id"])[0] == 0
    loaded("different", "crm:C-1", "billing:O-9")
    assert json.loads(loaded("suggestions", "--json")[1]) == []
    assert json.loads(loaded("find", "--json")[1])["total"] == 3


def _answers(monkeypatch, *answers):
    """script review's prompts; fails if it asks more than expected"""
    it = iter(answers)
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return next(it)
    monkeypatch.setattr(cli, "_ask", ask)
    return asked


def test_review_walks_the_suggestions(loaded, monkeypatch):
    asked = _answers(monkeypatch, "?", "s", "", "q")       # junk, same, keep the name, leave
    code, out, _ = loaded("review", "--by", "tester")
    assert code == 0 and "Same thing?" in out and "Evidence" in out and "1 joined" in out and "No suggestions left" in out
    assert any("which name wins" in p for p in asked) and "That's all" in asked[-1]
    assert json.loads(loaded("decisions", "--json")[1])[0]["by"] == "tester"


def test_review_picks_the_winning_value(loaded, monkeypatch):
    _answers(monkeypatch, "s", "2", "q")                     # the second name: billing's "northwind"
    loaded("review", "--by", "tester")
    e = json.loads(loaded("show", "crm:C-1", "--json")[1])
    assert e["name"] == "northwind" and e["overrides"]["name"]["by"] == "tester"
    _answers(monkeypatch, "s", "q")
    assert "which name wins" not in loaded("review")[1]      # nothing left to ask about


def test_review_no_pick(loaded, monkeypatch):
    asked = _answers(monkeypatch, "s", "q")
    loaded("review", "--no-pick")
    assert not any("wins" in p for p in asked)
    assert json.loads(loaded("show", "crm:C-1", "--json")[1])["overrides"] == {}


def test_review_undo(loaded, monkeypatch):
    _answers(monkeypatch, "s", "2", "u", "d", "u", "k", "q")   # join and pick, undo; different, undo; skip
    code, out, _ = loaded("review")
    assert code == 0 and out.count("Undid decision") == 2 and "1 skipped" in out
    assert json.loads(loaded("decisions", "--json")[1]) == []
    e = json.loads(loaded("show", "crm:C-1", "--json")[1])
    assert e["overrides"] == {} and e["records"] == 1             # apart again, and the picked name is gone


def test_review_undo_puts_an_earlier_override_back(loaded, monkeypatch):
    eid = json.loads(loaded("show", "crm:C-1", "--json")[1])["id"]
    client.Lattice("http://testserver", "crm").set_overrides(eid, {"name": "Northwind Ltd"}, by="earlier")
    _answers(monkeypatch, "s", "1", "u", "q")
    loaded("review")
    e = json.loads(loaded("show", "crm:C-1", "--json")[1])
    assert e["name"] == "Northwind Ltd" and e["records"] == 1      # the earlier override is back on its own
    assert json.loads(loaded("show", "billing:O-9", "--json")[1])["name"] == "northwind"


def test_review_skip_and_quit(loaded, monkeypatch):
    _answers(monkeypatch, "k")
    code, out, _ = loaded("review")
    assert code == 0 and "1 skipped" in out and "1 suggestion left" in out
    _answers(monkeypatch, "q")
    assert "0 joined" in loaded("review")[1]
    assert json.loads(loaded("decisions", "--json")[1]) == []


def test_review_joins_split_and_undo(loaded, monkeypatch):
    _answers(monkeypatch, "x 9", "x 2", "u", "k", "q")          # out of range, split billing's record, undo, keep
    code, out, _ = loaded("review", "--joins")
    assert code == 0 and "Right join?" in out and "Undid decision" in out and "1 kept together, 0 split" in out
    assert json.loads(loaded("show", "crm:P-1", "--json")[1])["records"] == 2
    _answers(monkeypatch, "x 2", "q")
    out = loaded("review", "--joins")[1]
    assert "1 split" in out
    assert json.loads(loaded("show", "crm:P-1", "--json")[1])["records"] == 1
    _answers(monkeypatch)                                         # nothing left to review, so no questions
    assert "0 kept together, 0 split" in loaded("review", "--joins")[1]


def test_split(loaded):
    code, out, _ = loaded("split", "email=ana@example.com", "billing:U-5", "--why", "not her")
    assert code == 0 and "split off" in out
    assert json.loads(loaded("show", "billing:U-5", "--json")[1])["records"] == 1
    assert json.loads(loaded("decisions", "--json")[1])[0]["why"] == "not her"
    code, _, err = loaded("split", "crm:P-1", "crm:C-1")
    assert code == 1 and "isn't one of" in err
    code, _, err = loaded("split", "crm:P-1", "crm:P-1")
    assert code == 1 and "only one record" in err


def test_review_needs_a_terminal(loaded, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    code, _, err = loaded("review")
    assert code == 2 and "needs a terminal" in err


def test_issues_and_events(loaded):
    code, out, _ = loaded("issues")
    assert code == 0 and "No issues" in out
    dup = loaded.tmp / "dup.csv"
    dup.write_text("key,kind,id.email\nZ,person,other@example.com\n")
    dangling = loaded.tmp / "dangling.json"
    dangling.write_text(json.dumps([{"type": "works_at", "from": "crm:P-1", "to": "crm:missing"}]))
    loaded("push", "relations", "hr", dangling)
    issues = json.loads(loaded("issues", "--json")[1])
    assert issues and issues[0]["type"] == "dangling"
    assert "relation end not found" in loaded("issues")[1]
    evs = [json.loads(ln) for ln in loaded("events", "--json")[1].splitlines()]
    assert evs and all(e["type"] == "mint" for e in evs)
    assert "mint" in loaded("events", "--since", evs[0]["seq"])[1]


def test_errors(run):
    code, _, err = run("find", "-n", "nope")
    assert code == 2 and "no namespace nope" in err
    with pytest.raises(SystemExit):
        cli.main(["decisions", "undo"])


def test_token_is_sent(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SERVER_TOKEN", "s3cret")            # the server's, apart from the client's $LATTICE_TOKEN
    monkeypatch.setenv("LATTICE_TOKEN", "s3cret")
    monkeypatch.setenv("LATTICE_URL", "http://testserver")
    tc = TestClient(create_app(config.Config(data_dir=str(tmp_path), token_env="SERVER_TOKEN"), Store(":memory:")))
    monkeypatch.setattr(client.requests, "Session", lambda: tc)
    onto = tmp_path / "o.yaml"
    onto.write_text(ONTOLOGY)
    assert cli.main(["ontology", "apply", str(onto), "-n", "crm"]) == 0
    monkeypatch.delenv("LATTICE_TOKEN")
    assert cli.main(["ontology", "apply", str(onto), "-n", "crm"]) == 2
    assert "401" in capsys.readouterr().err
    assert cli.main(["ontology", "apply", str(onto), "-n", "crm", "--token", "s3cret"]) == 0


def test_unreachable(monkeypatch, capsys):
    monkeypatch.delenv("LATTICE_NAMESPACE", raising=False)
    assert cli.main(["status", "--url", "http://127.0.0.1:9"]) == 2
    assert "can't reach Lattice at http://127.0.0.1:9" in capsys.readouterr().err


def test_help_lists_every_command(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    for c in ("serve", "status", "ontology", "push", "review", "suggestions", "same", "different", "issues", "events"):
        assert c in out


def test_export_formats_and_import(loaded):
    out = loaded.tmp / "crm-crosswalk.csv"
    assert loaded("export", "-o", out)[0] == 0
    assert out.read_text().startswith("source,key,entity,kind,name")
    assert loaded("export", "-o", loaded.tmp / "g.graphml")[0] == 0 and "<graphml" in (loaded.tmp / "g.graphml").read_text()
    code, out, _ = loaded("export", "-f", "entities.jsonl")
    assert code == 0 and len(out.splitlines()) == 3
    backup = loaded.tmp / "backup.json"
    loaded("export", "-o", backup)
    code, out, _ = loaded("import", backup, "-n", "copy")
    assert code == 0 and "Imported" in out
    a, b = (json.loads(loaded("find", "--json", "-n", ns)[1]) for ns in ("crm", "copy"))
    assert {e["id"] for e in a["entities"]} == {e["id"] for e in b["entities"]}        # ids survive the move
    code, _, err = loaded("import", backup, "-n", "copy")
    assert code == 2 and "already has records" in err
    notexport = loaded.tmp / "x.json"
    notexport.write_text("[]")
    assert "isn't a Lattice export" in loaded("import", notexport, "-n", "other")[2]


def test_decisions_import(loaded):
    f = loaded.tmp / "pairs.csv"
    f.write_text("a,b,same,why\ncrm:C-1,billing:O-9,yes,alias list\ncrm:nope,billing:O-9,no,\ncrm:P-1,billing:O-9,maybe,\n")
    code, out, _ = loaded("decisions", "import", f, "--by", "migration")
    assert code == 1 and "1 decision recorded, 2 failed" in out and "maybe" in out
    (d,) = json.loads(loaded("decisions", "--json")[1])
    assert d["same"] and d["by"] == "migration" and d["why"] == "alias list"


def test_set_and_clear(loaded):
    code, out, _ = loaded("set", "crm:P-1", "title=Lead buyer", "rank=3")
    assert code == 0 and "set by hand" in out
    e = json.loads(loaded("show", "crm:P-1", "--json")[1])
    assert e["attributes"]["title"] == "Lead buyer" and e["attributes"]["rank"] == 3
    e = json.loads(loaded("set", "crm:P-1", "--clear", "title", "--clear", "rank", "--json")[1])
    assert e["overrides"] == {} and e["attributes"]["title"] == "Buyer"
    assert loaded("set", "crm:P-1")[0] == 2


def test_delete(loaded):
    rel = json.loads(loaded("show", "crm:P-1", "--json")[1])["relations"][0]["id"]
    assert loaded("delete", "relation", rel)[0] == 0
    assert json.loads(loaded("show", "crm:P-1", "--json")[1])["relations"] == []
    assert loaded("delete", "record", "billing:O-9")[0] == 0
    assert loaded("show", "billing:O-9")[0] == 1
    assert loaded("delete", "record", "nocolon")[0] == 2


def test_scoring_and_uncertain_review(run, monkeypatch):
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
    from test_scoring import ONTO, people
    onto = run.tmp / "o.json"
    onto.write_text(json.dumps({**ONTO, "scoring": {"model": "probabilistic"}}))    # YAML is a superset of JSON
    assert run("ontology", "apply", onto, "-n", "p")[0] == 0
    crm, bill = people()
    for src, rows in (("crm", crm), ("billing", bill)):
        f = run.tmp / f"{src}.json"
        f.write_text(json.dumps(rows))
        assert run("push", "records", src, f, "-n", "p")[0] == 0
    code, out, _ = run("scoring", "-n", "p")
    assert code == 0 and "Probabilistic scoring" in out and "phone" in out
    m = json.loads(run("scoring", "-n", "p", "--json")[1])
    assert m["model"] == "probabilistic" and m["weights"]
    sugs = json.loads(run("suggestions", "-n", "p", "--json", "--limit", "1000")[1])
    nearest = min(sugs, key=lambda s: abs(s["score"] - 0.5))
    _answers(monkeypatch, "q")
    out = run("review", "-n", "p", "--uncertain")[1]
    assert "match probability" in out and nearest["a"] in out and "Weights" in out
    plain = run.tmp / "plain.yaml"
    plain.write_text(ONTOLOGY)
    run("ontology", "apply", plain, "-n", "r")
    assert "by rules" in run("scoring", "-n", "r")[1]
