"""Sync, dry runs, honest counts, readable events, source freshness, bulk accept, and the ontology's per-source rules."""
import json

import pytest

from lattice import client
from lattice.engine import Record, golden
from lattice.ontology import Ontology, validate
from lattice.store import Invalid, Store


def rec(key, email=None, name=None, **attrs):
    return {"key": key, "kind": "person", "name": name or key, "identifiers": {"email": email} if email else {},
            "attributes": attrs}


@pytest.fixture
def s():
    st = Store(":memory:")
    st.set_ontology("crm", {"identifiers": {"email": {"match": "exact", "unique": True}, "name": {"match": "suggest"}}})
    return st


# ---------------------------------------------------------------------------------------------- store
def test_relation_counts_are_honest(s):
    s.put_records("crm", [rec("A", "a@x"), rec("B", "b@x")], source="crm")
    rel = [{"type": "knows", "from": "crm:A", "to": "crm:B"}]
    assert s.put_relations("crm", rel, source="crm", replace=True) == {"added": 1, "updated": 0, "unchanged": 0, "removed": 0, "written": 1}
    assert s.put_relations("crm", rel, source="crm", replace=True) == {"added": 0, "updated": 0, "unchanged": 1, "removed": 0, "written": 1}
    rel[0]["attributes"] = {"since": 2020}
    assert s.put_relations("crm", rel, source="crm", replace=True)["updated"] == 1
    assert s.put_relations("crm", [], source="crm", replace=True)["removed"] == 1


def test_sources_know_their_last_sync(s):
    s.put_records("crm", [rec("A", "a@x")], source="crm", replace=True)
    s.put_relations("crm", [{"type": "knows", "from": "crm:A", "to": "crm:A"}], source="crm")
    s.put_records("crm", [rec("A", "a@x")], source="crm", replace=True)          # nothing changed: still a sync
    (src,) = s.sources("crm")
    assert src["records"] == 1 and src["relations"] == 1 and src["last_sync"] >= src["last_update"]
    assert src["last_counts"]["records"] == {"added": 0, "updated": 0, "unchanged": 1, "removed": 0}


def test_sync_resolves_once_and_names_its_cause(s):
    out = s.sync("crm", [{"source": "crm", "records": [rec("A", "a@x"), rec("B", "b@x")]},
                         {"source": "shop", "records": [rec("S1", "a@x")],
                          "relations": [{"type": "knows", "from": "shop:S1", "to": "crm:B"}]}])
    assert out["sources"]["shop"]["relations"]["added"] == 1 and "relations" not in out["sources"]["crm"]
    assert out["resolve"]["entities"] == 2
    ev = s.events("crm")
    assert {e["cause"]["what"] for e in ev} == {"sync"} and ev[0]["cause"]["sources"] == ["crm", "shop"]
    assert all(e["name"] and e["records"] for e in ev)
    # a missing key leaves that part alone; the same sync again changes nothing and doesn't resolve
    again = s.sync("crm", [{"source": "crm", "records": [rec("A", "a@x"), rec("B", "b@x")]}])
    assert again["sources"]["crm"]["records"]["unchanged"] == 2 and "resolve" not in again
    assert s.relations("crm")["total"] == 1


def test_sync_refuses_a_shrunken_source(s):
    s.sync("crm", [{"source": "crm", "records": [rec(f"P{i}", f"p{i}@x") for i in range(10)]}])
    with pytest.raises(Invalid, match="would remove 8"):
        s.sync("crm", [{"source": "crm", "records": [rec("P1", "p1@x"), rec("P2", "p2@x")]}])
    assert s.records("crm", limit=0)["total"] == 10
    assert s.sync("crm", [{"source": "crm", "records": []}], force=True)["sources"]["crm"]["records"]["removed"] == 10


def test_dry_run_changes_nothing_and_says_what_would(s):
    s.sync("crm", [{"source": "crm", "records": [rec("A", "a@x"), rec("B", "b@x")]}])
    before = (s.records("crm", limit=0)["total"], len(s.events("crm")))
    out = s.sync("crm", [{"source": "crm", "records": [rec("A", "a@x")]},
                         {"source": "shop", "records": [rec("S1", "a@x"), rec("S2", "z@x")]}], dry_run=True)
    assert (s.records("crm", limit=0)["total"], len(s.events("crm"))) == before
    assert out["dry_run"] and out["sources"]["crm"]["records"] == {"added": 0, "updated": 0, "unchanged": 1, "removed": 1}
    assert out["events"] == {"mint": 1, "retire": 1} and out["entities"] == {"now": 2, "after": 2}
    retire = next(e for e in out["changes"] if e["type"] == "retire")
    assert retire["name"] == "B" and retire["records"] == ["crm:B"]
    assert next(e for e in out["changes"] if e["type"] == "mint")["id"].startswith("new-")


def test_events_filter_and_retire_detail(s):
    s.put_records("crm", [rec("A", "a@x"), rec("B", "b@x")], source="crm", replace=True)
    s.put_records("crm", [rec("S1", "a@x")], source="shop", replace=True)
    s.put_records("crm", [rec("A", "a@x")], source="crm", replace=True)
    (r,) = s.events("crm", types=["retire"])
    assert r["records"] == ["crm:B"] and r["name"] == "B" and r["cause"] == {"what": "records", "source": "crm"}
    a = s.lookup("crm", "crm:A")[0]
    assert {e["type"] for e in s.events("crm", entity="shop:S1")} == {"mint"} and all(e["id"] == a for e in s.events("crm", entity=a))
    d = s.decide("crm", "crm:A", "shop:S1", False, by="ana")
    assert s.events("crm", types=["split"])[0]["cause"] == {"what": "decision", "decision": d["id"], "same": False, "by": "ana"}


def test_decide_many_resolves_once(s):
    s.put_records("crm", [rec("A", name="Ana"), rec("B", name="Ana"), rec("C", name="Cy"), rec("D", name="Cy")], source="crm")
    out = s.decide_many("crm", [{"a": "crm:A", "b": "crm:B", "same": True}, {"a": "crm:C", "b": "crm:D", "same": True}], by="bulk")
    assert len(out["ids"]) == 2 and out["resolve"]["entities"] == 2
    with pytest.raises(Exception, match=r"decisions\[1\]"):
        s.decide_many("crm", [{"a": "crm:A", "b": "crm:C", "same": True}, {"a": "crm:A", "b": "crm:NOPE", "same": True}])
    assert len(s.decisions("crm")) == 2                       # nothing recorded when one is wrong


# ---------------------------------------------------------------------------------------------- ontology
def test_sources_section_validates():
    assert validate({"sources": {"ner": {"identity_only": True}, "mx": {"values": {"status": {"OP": "active"}}}},
                     "fields": {"log": {"conflicts": False}}}) == []
    errs = validate({"sources": {"ner": {"identity_only": "yes", "weight": 1}, "mx": {"values": ["x"]}},
                     "fields": {"log": {"conflicts": "no"}}})
    assert len(errs) == 4


def test_golden_maps_values_and_keeps_identity_only_sources_out():
    o = Ontology({"sources": {"mx": {"values": {"status": {"OPERATING": "active"}, "crit": {"1": "A"}}},
                              "ner": {"identity_only": True}},
                  "fields": {"note": {"conflicts": False}}})
    g = golden([Record("sap", "1", "tag", "Pump A", attributes={"status": "active", "crit": "A", "note": "x"}, seq=1),
                Record("mx", "2", "tag", "PUMP A", attributes={"status": "OPERATING", "crit": 1, "note": "y"}, seq=2),
                Record("ner", "3", "", "pmp A", attributes={"confidence": 0.7, "status": "broken"}, seq=3)], o)
    assert g["attributes"] == {"status": "active", "crit": "A", "note": "x"}
    assert set(g["conflicts"]) == {"name"} and {c["source"] for c in g["conflicts"]["name"]} == {"sap", "mx"}
    alone = golden([Record("ner", "3", "", "pmp A", attributes={"confidence": 0.7}, seq=3)], o)
    assert alone["name"] == "pmp A" and alone["attributes"] == {"confidence": 0.7}


# ---------------------------------------------------------------------------------------------- the command line
def test_sync_command_and_dry_run(run):
    d = run.tmp / "sync"
    d.mkdir()
    (d / "crm.json").write_text(json.dumps({"records": [rec("A", "a@x"), rec("B", "b@x")],
                                            "relations": [{"type": "knows", "from": "crm:A", "to": "crm:B"}]}))
    (d / "shop.csv").write_text("key,kind,name,id.email\nS1,person,Ana,a@x\n")
    (d / "notes.txt").write_text("ignored")
    code, out, _ = run("sync", d, "--dry-run", "-n", "crm")
    assert code == 0 and "Dry run" in out and "0 → 2" in out
    code, out, _ = run("sync", d, "-n", "crm")
    assert code == 0 and "Resolved: 2 entities" in out
    code, out, _ = run("sync", d, "-n", "crm")
    assert "no change" in out and "Nothing changed" in out
    code, out, _ = run("sync", d, "--only", "shop", "--json", "-n", "crm")
    assert list(json.loads(out)["sources"]) == ["shop"]
    (d / "crm.json").write_text(json.dumps({"records": []}))
    code, out, _ = run("sync", d, "--dry-run", "-n", "crm")
    assert code == 1 and "would be refused" in out
    assert run("sync", d / "nope", "-n", "crm")[0] == 2


def test_events_command_filters(loaded, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    code, out, _ = loaded("events", "--type", "mint", "-n", "crm")
    assert code == 0 and "mint" in out and "merge" not in out and "← records from" in out
    assert loaded("events", "--type", "bogus", "-n", "crm")[0] == 2
    code, out, _ = loaded("events", "--entity", "crm:P-1", "--json", "-n", "crm")
    assert code == 0 and all(json.loads(x)["type"] == "mint" for x in out.splitlines())


def test_status_lists_sources_and_a_missing_namespace(loaded):
    """the console's Home tab draws this"""
    from rich.console import Console

    from lattice import client
    from lattice.console import status_view
    lt = client.Lattice("http://testserver", "crm")

    def show(view):
        con = Console(width=140, record=True, file=open(__import__("os").devnull, "w"))
        con.print(view)
        return con.export_text()
    out = show(status_view(lt.url, lt.service(), [lt.info()]))
    assert "Sources in crm" in out and "just now" in out
    assert "No namespace nope yet" in show(status_view(lt.url, lt.service(), [], missing="nope"))


def test_accept_needs_a_rule_and_joins_clear_pairs(loaded):
    assert loaded("accept", "-n", "crm")[0] == 2
    code, out, _ = loaded("accept", "--kind", "organization", "--dry-run", "-n", "crm")
    assert code == 0 and "would be joined" in out and "Northwind" in out
    assert len(client.Lattice("http://testserver", "crm").suggestions()) == 1
    code, out, _ = loaded("accept", "--kind", "organization", "-n", "crm")
    assert code == 0 and "Joined 1 pair" in out and "No suggestions left" in out
    assert client.Lattice("http://testserver", "crm").decisions()[0]["why"] == "lattice accept"


def test_clear_matches_leave_ties_for_a_person():
    from lattice.cli import clear_matches
    sugs = [{"a": "m1", "b": "t1", "score": 0.9}, {"a": "m2", "b": "t1", "score": 0.9},     # two mentions, one tag
            {"a": "m3", "b": "t2", "score": 0.9}, {"a": "m3", "b": "t3", "score": 0.9},     # one mention, two tags
            {"a": "m4", "b": "t4", "score": 0.8}, {"a": "m4", "b": "t5", "score": 0.95}]    # a better one exists
    clear, rest = clear_matches(sugs)
    assert [(s["a"], s["b"]) for s in clear] == [("m4", "t5")]                 # without a side: each side's single best
    for s in sugs:
        s["a_sources"], s["b_sources"] = ["ner"], ["sap"]
    clear, rest = clear_matches(sugs, "ner")                                     # mentions are the side that must be sure
    assert [(s["a"], s["b"]) for s in clear] == [("m1", "t1"), ("m2", "t1"), ("m4", "t5")]
    assert len(rest) == 3
