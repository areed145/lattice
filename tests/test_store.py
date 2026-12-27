"""The store: namespaces, records, references, relations, decisions, overrides, export and import.

Two namespaces stand in for the many clients Lattice is built for: "crm" (people and organizations from a CRM, a
billing system and a support desk, matched on email, suggested on similar names) and "plant" (an asset register in the
style of Fuzer: tags from SAP and Maximo matched on a canonical tag key, equipment with unique serials). Lattice knows
neither domain.
"""
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from lattice.store import Invalid, NotFound, Store

CRM = {
    "kinds": {"person": {"label": "Person"}, "organization": {"label": "Organization"}, "account": {"label": "Account"}},
    "relations": {"works_at": {"from": ["person"], "to": ["organization"]}, "owns": {}},
    "identifiers": {"email": {"normalize": ["trim", "lower"], "unique": True},
                    "name": {"match": "suggest", "normalize": ["lower", [",? (inc|llc)\\.?$", ""], "alnum"]},
                    "phone": {"match": "lookup", "normalize": ["digits"]}},
}
PLANT = {
    "strict": True,
    "kinds": {"tag": {}, "equipment": {}},
    "relations": {"installed_at": {"from": ["equipment"], "to": ["tag"], "dated": True}},
    "identifiers": {"tag_key": {"normalize": ["upper", "alnum"]}, "serial": {"normalize": ["upper"], "unique": True}},
    "source_priority": ["sap", "maximo"],
}


def ana(**kw):
    return {"key": "P-1", "kind": "person", "name": "Ana Trujillo", "identifiers": {"email": "Ana@Northwind.example", "phone": "+1 555 0100"},
            "attributes": {"title": "Buyer"}, **kw}


def test_records_resolve_on_write_across_sources(store):
    store.set_ontology("crm", CRM)
    store.put_records("crm", [ana()], source="crm")
    r = store.put_records("crm", [{"key": "u/812", "kind": "person", "name": "Ana T.",
                                   "identifiers": [["email", " ana@northwind.example "]]}], source="support")
    assert r["added"] == 1 and r["resolve"]["entities"] == 1
    eid = store.lookup("crm", "crm:P-1")[0]
    assert store.lookup("crm", "support:u/812") == [eid]
    assert store.lookup("crm", "email=ANA@northwind.example") == [eid]
    assert store.lookup("crm", "phone=15550100") == [eid]
    e = store.entity("crm", eid)
    assert e["sources"] == ["crm", "support"] and len(e["members"]) == 2 and e["attributes"]["title"] == "Buyer"


def test_a_search_needs_each_word_somewhere(store):
    store.set_ontology("crm", CRM)
    store.put_records("crm", [ana()], source="crm")
    for q in ("ana trujillo", "trujillo ANA", "ana northwind", "buyer  ana", "P-1"):
        assert store.entities("crm", q=q)["total"] == 1, q
    assert store.entities("crm", q="ana smith")["total"] == 0 and store.entities("crm", q=" ")["total"] == 1


def test_an_unchanged_record_is_not_rewritten_and_replace_removes_the_rest(store):
    store.put_records("crm", [ana(), {"key": "P-2", "name": "Thomas Hardy"}], source="crm")
    again = store.put_records("crm", [ana()], source="crm", replace=True)
    assert again == {"added": 0, "updated": 0, "unchanged": 1, "removed": 1, "resolve": again["resolve"]}
    assert store.records("crm")["total"] == 1
    with pytest.raises(Invalid):
        store.put_records("crm", [ana()], replace=True)


def test_a_renamed_key_keeps_its_entity_and_old_refs_still_resolve(store):
    store.put_records("crm", [ana()], source="crm")
    eid = store.lookup("crm", "crm:P-1")[0]
    store.put_records("crm", [ana(key="P-1001", previous_keys=["P-1"])], source="crm")
    assert store.lookup("crm", "crm:P-1001") == [eid] == store.lookup("crm", "crm:P-1")
    assert store.records("crm")["total"] == 1


def test_strict_ontology_rejects_what_it_does_not_declare(store):
    store.set_ontology("plant", PLANT)
    with pytest.raises(Invalid, match="kind pump"):
        store.put_records("plant", [{"key": "1", "kind": "pump"}], source="sap")
    with pytest.raises(Invalid, match="relation type feeds"):
        store.put_relations("plant", [{"type": "feeds", "from": "sap:1", "to": "sap:2"}], source="sap")


def test_fuzer_style_tags_equipment_and_dated_relations(store):
    store.set_ontology("plant", PLANT)
    store.put_records("plant", [{"key": "OSB-20-P1001A", "kind": "tag", "identifiers": {"tag_key": "20-P-1001A"}, "attributes": {"area": "20"}},
                                {"key": "EQ-1", "kind": "equipment", "name": "Export pump", "identifiers": {"serial": "SN40123"},
                                 "attributes": {"manufacturer": "Sulzer"}}], source="sap")
    store.put_records("plant", [{"key": "OSB/20/P-1001A", "kind": "tag", "identifiers": {"tag_key": "20P1001A"}},
                                {"key": "A-77", "kind": "equipment", "identifiers": {"serial": "sn40123"},
                                 "attributes": {"manufacturer": "SULZER PUMPS"}}], source="maximo")
    assert store.entities("plant")["total"] == 2
    pump = store.lookup("plant", "serial=SN40123")[0]
    assert store.entity("plant", pump)["attributes"]["manufacturer"] == "Sulzer"     # sap before maximo
    store.put_relations("plant", [
        {"type": "installed_at", "from": "serial=SN40123", "to": "tag_key=20-P-1001A", "valid_from": "2024-01-01", "valid_to": "2026-06-01"}],
        source="sap")
    assert store.relations("plant", entity=pump, at="2025-01-01")["total"] == 1
    assert store.relations("plant", entity=pump, at="2026-07-01")["total"] == 0
    assert store.ontology_report("plant")["disallowed_relations"] == []


def test_relations_follow_merges_and_report_dangling_ends(store):
    store.set_ontology("crm", CRM)
    store.put_records("crm", [ana(), {"key": "C-100", "kind": "organization", "name": "Northwind Traders"}], source="crm")
    store.put_relations("crm", [{"type": "works_at", "from": "crm:P-1", "to": "crm:C-100"},
                                {"type": "works_at", "from": "crm:P-1", "to": "crm:missing"}], source="crm")
    iss = store.issues("crm")
    assert [i["ref"] for i in iss if i["type"] == "dangling"] == ["crm:missing"]
    org = store.lookup("crm", "crm:C-100")[0]
    n = store.neighbors("crm", org)
    assert {e["name"] for e in n["entities"]} == {"Northwind Traders", "Ana Trujillo"} and len(n["relations"]) == 1
    # a second source's copy of the person joins her: the relation still points at the one entity
    store.put_records("crm", [{"key": "U-5", "kind": "person", "identifiers": {"email": "ana@northwind.example"}}], source="billing")
    g = store.graph("crm")
    assert len(g["entities"]) == 2 and len(g["relations"]) == 1


def test_suggestions_decisions_and_merged_ids(store):
    store.set_ontology("crm", CRM)
    store.put_records("crm", [{"key": "C-100", "kind": "organization", "name": "Northwind Traders", "identifiers": {"name": "Northwind Traders"}}], source="crm")
    store.put_records("crm", [{"key": "CUST-77", "kind": "organization", "name": "Northwind Traders, Inc.",
                               "identifiers": {"name": "Northwind Traders, Inc."}}], source="billing")
    s = store.suggestions("crm")
    assert len(s) == 1 and s[0]["reasons"][0]["identifier"] == "name"
    a, b = store.lookup("crm", "crm:C-100")[0], store.lookup("crm", "billing:CUST-77")[0]
    d = store.decide("crm", a, b, True, by="reviewer")
    assert d["entity"] in (a, b) and store.entities("crm")["total"] == 1
    loser = b if d["entity"] == a else a
    e = store.entity("crm", loser)                 # the merged id still opens the entity
    assert e["id"] == d["entity"] and e["requested"] == loser and loser in e["former_ids"]
    assert store.suggestions("crm") == []
    # undo it: they split again, and "different" keeps them from being suggested
    store.undecide("crm", d["id"])
    store.decide("crm", "crm:C-100", "billing:CUST-77", False)
    assert store.entities("crm")["total"] == 2 and store.suggestions("crm") == []
    assert {"mint", "merge", "split"} <= {ev["type"] for ev in store.events("crm")}


def test_overrides_win_and_survive_a_merge(store):
    store.put_records("crm", [ana()], source="crm")
    eid = store.lookup("crm", "crm:P-1")[0]
    e = store.set_overrides("crm", eid, {"name": "Ana Trujillo-Moreno", "region": "West"}, by="reviewer")
    assert e["name"] == "Ana Trujillo-Moreno" and e["attributes"]["region"] == "West"
    store.put_records("crm", [{"key": "U-5", "name": "zz", "identifiers": {"email": "Ana@Northwind.example"}}], source="billing")
    assert store.entity("crm", eid)["name"] == "Ana Trujillo-Moreno"
    e = store.set_overrides("crm", eid, {"region": None})
    assert "region" not in e["attributes"]


def test_namespaces_are_separate(store):
    store.set_ontology("crm", CRM)
    store.set_ontology("plant", PLANT)
    store.put_records("crm", [ana()], source="sap")
    store.put_records("plant", [{"key": "P-1", "kind": "tag"}], source="sap")
    assert store.lookup("crm", "sap:P-1") != store.lookup("plant", "sap:P-1")
    assert [n["name"] for n in store.namespaces()] == ["crm", "plant"]
    with pytest.raises(NotFound):
        store.ensure_ns("nope", create=False)


def test_export_and_import_keep_ids_decisions_and_overrides(store):
    from lattice.store import Store
    store.set_ontology("crm", CRM)
    store.put_records("crm", [ana(), {"key": "C-100", "kind": "organization", "name": "Northwind"}], source="crm")
    store.decide("crm", "crm:P-1", "crm:C-100", False, why="a person isn't a company")
    eid = store.lookup("crm", "crm:P-1")[0]
    store.set_overrides("crm", eid, {"name": "Ana T."})
    store.put_relations("crm", [{"type": "works_at", "from": "crm:P-1", "to": "crm:C-100"}], source="crm")
    doc = store.export("crm")
    other = Store(":memory:")
    other.import_("crm", doc)
    assert other.lookup("crm", "crm:P-1") == [eid] and other.entity("crm", eid)["name"] == "Ana T."
    assert other.relations("crm")["total"] == 1 and len(other.decisions("crm")) == 1
    with pytest.raises(Invalid):
        other.import_("crm", doc)


def test_bad_input_says_what_is_wrong(store):
    with pytest.raises(Invalid, match="key"):
        store.put_records("crm", [{"name": "no key"}], source="crm")
    with pytest.raises(Invalid, match="source"):
        store.put_records("crm", [{"key": "1"}])
    with pytest.raises(Invalid, match="namespace"):
        store.put_records("Bad NS", [{"key": "1"}], source="crm")
    with pytest.raises(ValueError, match="match"):
        store.set_ontology("crm", {"identifiers": {"email": {"match": "maybe"}}})


def test_removing_every_record_retires_the_entity(store):
    store.put_records("h", [{"key": "1"}, {"key": "2"}], source="a", replace=True)
    gone = store.lookup("h", "a:2")[0]
    store.put_records("h", [{"key": "1"}], source="a", replace=True)
    assert store.lookup("h", gone) == [] and store.entities("h")["total"] == 1
    assert [e["type"] for e in store.events("h") if e["id"] == gone] == ["mint", "retire"]


def test_lookups_follow_writes(store):
    store.set_ontology("h", {"identifiers": {"mac": {"normalize": ["lower"]}}})
    store.put_records("h", [{"key": "1", "identifiers": {"mac": "AA"}}], source="a")
    one = store.lookup("h", "mac=aa")
    store.put_records("h", [{"key": "2", "identifiers": {"mac": "aa"}}], source="b")
    assert store.lookup("h", "b:2") == one
    store.put_records("h", [{"key": "1", "identifiers": {"mac": "cc"}}], source="a")
    assert store.lookup("h", "mac=AA") == store.lookup("h", "b:2") != store.lookup("h", "a:1")


def test_issues_leave_out_refusals_a_decision_explains(store):
    store.put_records("h", [{"key": "1", "identifiers": {"tag": "P1"}}], source="a")
    store.put_records("h", [{"key": "2", "identifiers": {"tag": "P1"}}], source="b")
    store.decide("h", "a:1", "b:2", same=False)
    assert store.issues("h") == [] and store.issues("h", decided=True)[0]["type"] == "refused"


def test_the_example_ontologies_are_valid(store):
    import os
    import yaml
    root = os.path.join(os.path.dirname(__file__), "..", "examples")
    for name in ("crm", "plant", "usecases/homelab", "usecases/fuzer", "usecases/customers"):
        with open(os.path.join(root, name, "ontology.yaml")) as f:
            store.set_ontology(name.split("/")[-1], yaml.safe_load(f))


def test_an_entity_whose_last_record_is_removed_retires(store):
    store.put_records("x", [{"key": "1", "name": "a"}, {"key": "2", "name": "b"}], source="s", replace=True)
    gone = store.lookup("x", "s:2")[0]
    res = store.put_records("x", [{"key": "1", "name": "a"}], source="s", replace=True)
    assert res["resolve"]["events"] == {"retire": 1} and store.entities("x")["total"] == 1
    assert store.events("x")[-1] == {**store.events("x")[-1], "type": "retire", "id": gone}
    store.put_records("x", [{"key": "1", "name": "a"}], source="s")
    store.delete_record("x", "s", "1")
    assert store.entities("x")["total"] == 0


def test_a_renamed_record_keeps_its_decisions(store):
    store.put_records("crm", [{"key": "A", "identifiers": {"serial": "X"}}], source="s1")
    store.put_records("crm", [{"key": "B", "identifiers": {"serial": "Y"}}], source="s2")
    store.decide("crm", "s1:A", "s2:B", False)
    store.put_records("crm", [{"key": "B", "identifiers": {"serial": "X"}}], source="s2")
    assert store.entities("crm")["total"] == 2
    store.put_records("crm", [{"key": "B2", "previous_keys": ["B"], "identifiers": {"serial": "X"}}], source="s2")
    assert store.entities("crm")["total"] == 2
    assert [(d["a"], d["b"]) for d in store.decisions("crm")] == [("s1:A", "s2:B2")]


def test_a_decision_on_an_old_key_follows_renames_made_before_the_fix(store):
    store.put_records("crm", [{"key": "A", "identifiers": {"serial": "X"}}, {"key": "B", "identifiers": {"serial": "Y"}}], source="s")
    store.put_records("crm", [{"key": "B2", "previous_keys": ["B"], "identifiers": {"serial": "Y"}}], source="s")
    store.db.execute("INSERT INTO decision (ns, a, b, same, by, why, at) VALUES ('crm', 's:A', 's:B', 0, '', '', 0)")
    store.put_records("crm", [{"key": "B2", "identifiers": {"serial": "X"}}], source="s")
    assert store.entities("crm")["total"] == 2


def test_an_import_that_fails_partway_leaves_nothing_behind(store):
    from lattice.store import Store
    store.set_ontology("crm", CRM)
    store.put_records("crm", [ana()], source="crm")
    doc = store.export("crm")
    doc["decisions"] = [{"b": "crm:P-1", "same": True}]           # no "a": fails after records were written
    other = Store(":memory:")
    with pytest.raises(Invalid, match="not a Lattice export"):
        other.import_("crm", doc)
    assert other.q("SELECT count(*) c FROM record")[0]["c"] == 0
    assert other.q("SELECT count(*) c FROM namespace")[0]["c"] == 0
    doc["decisions"] = []
    other.import_("crm", doc)                                      # and a retry works
    assert other.records("crm")["total"] == 1


def test_a_sync_that_fails_on_one_source_writes_none(store, monkeypatch):
    store.put_records("crm", [ana()], source="crm")
    real = store.put_relations

    def boom(*a, **kw):
        raise RuntimeError("disk full")
    monkeypatch.setattr(store, "put_relations", boom)
    with pytest.raises(RuntimeError):
        store.sync("crm", [{"source": "billing", "records": [{"key": "U-1", "name": "Ana"}], "relations": []}], force=True)
    monkeypatch.setattr(store, "put_relations", real)
    assert store.records("crm", source="billing")["total"] == 0


def test_a_key_used_again_after_a_rename_names_the_new_record(store):
    store.put_records("crm", [{"key": "A", "identifiers": {"serial": "X"}}], source="s")
    store.put_records("crm", [{"key": "A2", "previous_keys": ["A"], "identifiers": {"serial": "X"}}], source="s")
    assert store.lookup("crm", "s:A") == store.lookup("crm", "s:A2")
    store.put_records("crm", [{"key": "A", "identifiers": {"serial": "Y"}}], source="s")
    assert store.lookup("crm", "s:A") != store.lookup("crm", "s:A2")
    assert store.get_record("crm", "s", "A")["identifiers"] == [["serial", "Y"]]
    store.decide("crm", "s:A", "s:A2", True)
    assert store.lookup("crm", "s:A") == store.lookup("crm", "s:A2")


def test_a_thing_missing_from_one_load_comes_back_as_itself(store):
    home = [{"key": "1", "kind": "device", "name": "Lamp"}, {"key": "2", "kind": "device", "name": "Plug"}]
    store.put_records("h", home, source="ha", replace=True)
    eid = store.resolve_one("h", "ha:2")
    store.set_overrides("h", eid, {"name": "Desk plug"}, by="ana")
    store.put_records("h", home[:1], source="ha", replace=True)
    assert store.follow("h", eid) is None
    plan = store.sync("h", [{"source": "ha", "records": home}], dry_run=True)
    assert [(c["type"], c["id"], c["returned"]) for c in plan["changes"]] == [("mint", eid, True)]
    store.sync("h", [{"source": "ha", "records": home}])
    assert store.resolve_one("h", "ha:2") == eid and store.entity("h", eid)["name"] == "Desk plug"
    assert [(e["type"], e.get("returned")) for e in store.events("h", entity=eid)] == [("mint", None), ("retire", None), ("mint", True)]


def test_a_record_that_comes_back_does_not_take_the_id_other_records_have(store):
    store.set_ontology("h", {"identifiers": {"mac": {}}})
    for src in ("ha", "eero"):
        store.put_records("h", [{"key": "1", "identifiers": {"mac": "aa"}}], source=src)
    eid = store.resolve_one("h", "ha:1")
    store.delete_record("h", "ha", "1")
    store.put_records("h", [{"key": "1", "identifiers": {"mac": "bb"}}], source="ha")          # another thing now
    assert store.resolve_one("h", "eero:1") == eid != store.resolve_one("h", "ha:1")
    assert "split" not in {e["type"] for e in store.events("h")}
    for src in ("ha", "eero"):                                                                 # after a merge: the id kept
        store.delete_record("h", src, "1")
    store.put_records("h", [{"key": "1", "identifiers": {"mac": "aa"}}], source="ha")
    store.put_records("h", [{"key": "1", "identifiers": {"mac": "aa"}}], source="eero")
    assert store.resolve_one("h", "ha:1") == store.resolve_one("h", "eero:1")


def test_a_restored_export_still_knows_what_came_back(store):
    store.put_records("h", [{"key": "1"}, {"key": "2"}], source="ha", replace=True)
    eid = store.resolve_one("h", "ha:2")
    store.put_records("h", [{"key": "1"}], source="ha", replace=True)
    store.import_("copy", store.export("h"))
    assert store.entities("copy")["total"] == 1
    store.put_records("copy", [{"key": "1"}, {"key": "2"}], source="ha", replace=True)
    assert store.resolve_one("copy", "ha:2") == eid


@pytest.mark.parametrize("order", [("ha", "eero"), ("eero", "ha")])
def test_a_record_comes_back_as_another_one_leaves_in_the_same_sync(store, order):
    store.set_ontology("h", {"identifiers": {"mac": {}}})
    lamp = [{"key": "1", "identifiers": {"mac": "aa"}}]
    store.sync("h", [{"source": "ha", "records": lamp}, {"source": "eero", "records": lamp}])
    eid = store.resolve_one("h", "ha:1")
    store.sync("h", [{"source": "ha", "records": []}], force=True)
    now = {"ha": lamp, "eero": []}
    batches = [{"source": s, "records": now[s]} for s in order]
    assert store.sync("h", batches, dry_run=True)["events"] == {}
    store.sync("h", batches, force=True)
    assert store.resolve_one("h", "ha:1") == eid and [e["type"] for e in store.events("h")] == ["mint"]


def test_a_key_used_again_after_a_rename_is_a_new_thing(store):
    store.put_records("h", [{"key": "K"}], source="a")
    store.delete_record("h", "a", "K")
    store.put_records("h", [{"key": "P"}], source="a")
    was_p = store.resolve_one("h", "a:P")
    store.put_records("h", [{"key": "K", "previous_keys": ["P"]}], source="a")
    store.put_records("h", [{"key": "K2", "previous_keys": ["K"]}], source="a")
    assert store.resolve_one("h", "a:K2") == was_p
    store.put_records("h", [{"key": "K"}], source="a")
    assert store.events("h")[-1]["type"] == "mint" and not store.events("h")[-1].get("returned")


def test_a_thing_gone_and_renamed_comes_back_under_its_new_key(store):
    store.put_records("h", [{"key": "old"}], source="a")
    eid = store.resolve_one("h", "a:old")
    store.delete_record("h", "a", "old")
    store.put_records("h", [{"key": "new", "previous_keys": ["old"]}], source="a")
    assert store.resolve_one("h", "a:new") == eid


def test_a_record_that_comes_back_as_part_of_another_thing_merges_its_old_id_into_that(store):
    store.set_ontology("h", {"identifiers": {"mac": {}}})
    store.put_records("h", [{"key": "1", "name": "Plug"}], source="ha")
    was = store.resolve_one("h", "ha:1")
    store.delete_record("h", "ha", "1")
    store.put_records("h", [{"key": "9", "identifiers": {"mac": "aa"}}], source="eero")
    now = store.resolve_one("h", "eero:9")
    store.put_records("h", [{"key": "1", "name": "Plug", "identifiers": {"mac": "aa"}}], source="ha")
    assert store.follow("h", was) == now == store.resolve_one("h", "ha:1")


def test_reads_at_the_same_moment_each_get_their_own_answer(tmp_path):
    """#137: threads running the same SQL share one prepared statement, so a read could fail or get another's rows"""
    store, start = Store(str(tmp_path / "lattice.db")), threading.Barrier(4)

    def read(k):
        start.wait()
        return [got for _ in range(3000) if (got := store.q("SELECT ? AS ns", k)[0]["ns"]) != k]

    with ThreadPoolExecutor(4) as pool:                  # a read that fails raises here
        assert list(pool.map(read, range(4))) == [[], [], [], []]


def test_a_read_waits_for_another_threads_transaction(store):
    """a read from another thread never sees half of a change, and one inside the transaction still works"""
    store.ensure_ns("crm")
    seen, reader = [], threading.Thread(target=lambda: seen.append([n["name"] for n in store.namespaces()]))
    with store._tx():
        store.ensure_ns("half")
        reader.start()
        reader.join(0.2)
        assert not seen and [n["name"] for n in store.namespaces()] == ["crm", "half"]
        store.db.execute("DELETE FROM namespace WHERE name='half'")
    reader.join(5)
    assert seen == [["crm"]]


def in_another_thread(fn):
    """what fn returns in a thread of its own, or a failure when it hangs"""
    got = []
    t = threading.Thread(target=lambda: got.append(fn()), daemon=True)
    t.start()
    t.join(5)
    assert got, "it hangs"
    return got[0]


def test_a_write_that_cannot_start_lets_the_next_one_in(tmp_path):
    """#138: another process holds the database, so BEGIN fails. The lock stayed held, and every other thread hung"""
    path = str(tmp_path / "lattice.db")
    store, other = Store(path), sqlite3.connect(path, isolation_level=None)
    store.db.execute("PRAGMA busy_timeout=50")
    other.execute("BEGIN IMMEDIATE")
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        store.put_records("crm", [ana()], source="crm")
    other.execute("ROLLBACK")
    assert in_another_thread(store.namespaces) == []
    assert in_another_thread(lambda: store.put_records("crm", [ana()], source="crm"))["added"] == 1
    assert other.execute("SELECT count(*) FROM record").fetchone()[0] == 1        # committed, not left open


def test_a_write_that_cannot_commit_is_rolled_back(store):
    """#138: a failed COMMIT left the transaction open, so every write after it failed too"""
    class Full:
        def __init__(self, db):
            self.db = db

        def execute(self, sql, *args):
            if sql == "COMMIT":
                raise sqlite3.OperationalError("disk I/O error")
            return self.db.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self.db, name)

    store.ensure_ns("crm")
    db, store.db = store.db, Full(store.db)
    with pytest.raises(sqlite3.OperationalError, match="disk"), store._tx():
        store.ensure_ns("lost")
    store.db = db
    assert [n["name"] for n in in_another_thread(store.namespaces)] == ["crm"]
    assert in_another_thread(lambda: store.put_records("crm", [ana()], source="crm"))["added"] == 1
