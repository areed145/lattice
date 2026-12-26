"""The lattice command against the real app, in process: the scripting commands, their --json and exit codes, and
the shape of the command line (a bare `lattice` is the console, `serve` is headless)."""
import json

import pytest
from conftest import ONTOLOGY
from starlette.testclient import TestClient

from lattice import cli, client, config
from lattice.app import create_app
from lattice.store import Store

pytestmark = pytest.mark.filterwarnings("ignore:You should not use the 'timeout'")   # TestClient, on the client's timeout

def test_read_rows_csv_columns(tmp_path):
    p = tmp_path / "r.csv"
    p.write_text("key,kind,id.serial,attr.model,site,empty\nA1,pump,SN1,X,north,\n")
    assert cli.read_rows(str(p), "records") == [{"key": "A1", "kind": "pump", "identifiers": {"serial": "SN1"},
                                                 "attributes": {"model": "X", "site": "north"}}]
    p = tmp_path / "rel.csv"
    p.write_text("type,from,to,confidence\nfeeds,a:1,b:2,0.5\n")
    assert cli.read_rows(str(p), "relations") == [{"type": "feeds", "from": "a:1", "to": "b:2", "confidence": 0.5}]


def api(ns="crm"):
    return client.Lattice("http://testserver", ns)


def test_push(loaded):
    res = api().entities()
    assert res["total"] == 3
    ana = next(e for e in res["entities"] if e["name"] == "Ana Trujillo")
    assert ana["sources"] == ["billing", "crm"]
    code, out, _ = loaded("push", "records", "crm", loaded.tmp / "crm.csv", "--json", "--replace")
    assert code == 0 and json.loads(out)["unchanged"] == 2


def test_the_only_namespace_is_the_default(loaded):
    assert loaded("resolve")[0] == 0
    loaded("ontology", "apply", loaded.tmp / "ontology.yaml", "-n", "other")
    code, _, err = loaded("resolve")
    assert code == 2 and "which namespace" in err and "crm, other" in err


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
    before = api().lookup("crm:C-1")
    loaded("push", "records", "crm", one, "--replace", "--force")
    after = {e["id"] for e in api().entities()["entities"]}
    assert len(after) == 2 and before not in after          # Northwind's only record is gone, so its entity retires
    assert any(e["type"] == "retire" for e in map(json.loads, loaded("events", "--json")[1].splitlines()))


def test_ontology_show_and_check(loaded):
    code, out, _ = loaded("ontology", "show")
    assert code == 0 and "email:" in out                     # YAML, to edit and check in
    assert json.loads(loaded("ontology", "show", "--json")[1])["identifiers"]["email"]["match"] == "exact"
    assert loaded("ontology", "check")[0] == 0
    strict = loaded.tmp / "strict.yaml"
    strict.write_text("strict: true\nkinds: {person: {}}\nidentifiers: {email: {match: exact}}\n")
    code, out, _ = loaded("ontology", "check", strict)
    assert code == 1 and "organization is used but not declared" in out and "strict will refuse" in out
    res = json.loads(loaded("ontology", "check", strict, "--json")[1])
    assert res["before"]["suggestions"] == 1 and res["after"]["suggestions"] == 0
    assert api().info()["suggestions"] == 1                  # nothing changed
    bad = loaded.tmp / "bad.yaml"
    bad.write_text("kinds: 3\n")
    code, _, err = loaded("ontology", "check", bad)
    assert code == 1 and "isn't valid" in err


def test_accept(loaded):
    code, out, _ = loaded("accept", "--kind", "organization", "--dry-run")
    assert code == 0 and "would be joined" in out and api().info()["suggestions"] == 1
    code, out, _ = loaded("accept")
    assert code == 2                                         # a rule is required
    code, out, _ = loaded("accept", "--kind", "organization", "--by", "rule")
    assert code == 0 and "Joined 1 pair" in out
    assert api().decisions()[0]["by"] == "rule" and api().info()["suggestions"] == 0


def test_events_and_queue_changes(loaded):
    evs = [json.loads(ln) for ln in loaded("events", "--json")[1].splitlines()]
    assert evs and all(e["type"] == "mint" for e in evs)
    assert "mint" in loaded("events", "--since", evs[0]["seq"])[1]
    code, _, err = loaded("events", "--type", "nope")
    assert code == 2 and "mint, merge, split or retire" in err
    cs = [json.loads(ln) for ln in loaded("events", "--queue", "--json")[1].splitlines()]
    assert cs and cs[0]["change"] == "open"
    loaded("accept", "--kind", "organization")
    last = loaded("events", "--queue", "--since", cs[-1]["seq"])[1]
    assert "close" in last


def test_errors(run):
    code, _, err = run("resolve", "-n", "nope")
    assert code == 2 and "nope" in err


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
    assert cli.main(["resolve", "--url", "http://127.0.0.1:9"]) == 2
    assert "can't reach Lattice at http://127.0.0.1:9" in capsys.readouterr().err
    assert cli.main(["--url", "http://127.0.0.1:9", "--no-splash"]) == 2      # the console, too


def test_help_has_the_console_and_headless(capsys):
    assert cli.main(["--help"]) == 0
    out = capsys.readouterr().out
    assert "Console (The Default)" in out and "Headless And Scripting" in out
    for c in ("serve", "sync", "push", "resolve", "ontology", "accept", "events", "export", "import", "--no-splash"):
        assert c in out
    cmds = out[out.index("Headless And Scripting"):]
    for gone in ("review ", "suggestions", "status", "tui ", "find ", "show "):
        assert f"    {gone}" not in cmds


def test_a_bare_lattice_opens_the_console(loaded, monkeypatch):
    seen = {}
    import lattice.tui

    def fake(lt, **kw):
        seen.update(ns=lt.ns, **kw)
        return 0
    monkeypatch.setattr(lattice.tui, "run_tui", fake)
    assert loaded("--by", "me", "--refresh", "0", "--no-splash")[0] == 0
    assert seen == {"ns": "crm", "by": "me", "refresh": 0.0, "splash": False, "namespaces": ["crm"], "tab": "home"}
    loaded("ontology", "apply", loaded.tmp / "ontology.yaml", "-n", "other")
    assert loaded()[0] == 0 and seen["ns"] == "crm" and seen["namespaces"] == ["crm", "other"]   # the first; N switches
    assert loaded("-n", "other")[0] == 0 and seen["ns"] == "other"
    assert loaded("--tab", "review")[0] == 0 and seen["tab"] == "review"
    assert loaded("--tab", "queue")[0] == 0 and seen["tab"] == "queue"              # one there used to be
    code, _, err = loaded("--tab", "nope")
    assert code == 2 and "no tab nope" in err
    code, _, err = loaded("-n", "nope")
    assert code == 2 and "no namespace nope" in err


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
    a, b = (api(ns).entities() for ns in ("crm", "copy"))
    assert {e["id"] for e in a["entities"]} == {e["id"] for e in b["entities"]}        # ids survive the move
    code, _, err = loaded("import", backup, "-n", "copy")
    assert code == 2 and "already has records" in err
    notexport = loaded.tmp / "x.json"
    notexport.write_text("[]")
    assert "isn't a Lattice export" in loaded("import", notexport, "-n", "other")[2]


def test_decisions_import(loaded):
    f = loaded.tmp / "pairs.csv"
    f.write_text("a,b,same,why\ncrm:C-1,billing:O-9,yes,alias list\ncrm:nope,billing:O-9,no,\ncrm:P-1,billing:O-9,maybe,\n")
    code, out, _ = loaded("import", "--decisions", f, "--by", "migration")
    assert code == 1 and "1 decision recorded, 2 failed" in out and "maybe" in out
    (d,) = api().decisions()
    assert d["same"] and d["by"] == "migration" and d["why"] == "alias list"


def test_edits_from_the_command_line_and_a_file(loaded):
    def edit(*argv):
        code, out, err = loaded("edit", *argv, "--by", "ana")
        assert code == 0, err
        return " ".join(out.split())
    assert "Ana Trujillo: title Buyer → Lead" in edit("set", "crm:P-1", "title=Lead", "--dry-run", "--why", "promoted")
    assert "No edits yet" in edit("list")
    assert "Edit 1." in edit("set", "crm:P-1", "title=Lead", "--why", "promoted")
    assert "added Contoso (organization)" in edit("add", "organization", "Contoso", "region=West")
    (loaded.tmp / "set.csv").write_text("thing,title,region\ncrm:P-1,null,East\nhand:contoso,,North\n")
    assert "region nothing → East" in edit("set", "--file", loaded.tmp / "set.csv")
    (loaded.tmp / "rel.csv").write_text("type,from,to,valid_from,desk\nworks_at,crm:P-1,hand:contoso,2026-01-01,12\n")
    assert "Ana Trujillo works_at Contoso: added" in edit("relate", "--file", loaded.tmp / "rel.csv")
    rid = 2                                               # after the one crm sent
    assert "valid_to nothing → 2026-06-01" in edit("correct", rid, "--valid-to", "2026-06-01")
    assert "taken away" in edit("unrelate", rid)
    assert "retired Contoso" in edit("retire", "hand:contoso")
    assert "Contoso" in edit("retired") and "promoted" in edit("list")
    assert "Edit 1 can't" not in edit("undo", "7") and "Contoso" not in edit("retired")
    code, _, err = loaded("edit", "undo", "1")
    assert code == 2 and "Take edit 3 back first" in err
    code, _, err = loaded("edit", "set", "crm:P-1")
    assert code == 2 and "field=value" in err
