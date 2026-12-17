"""The store: namespaces, records, references, relations, decisions, overrides, export and import.

Two namespaces stand in for the two clients Lattice is built for: "homelab" (devices from Home Assistant and Proxmox,
matched on MAC address, suggested on name) and "plant" (an asset register in the style of Fuzer: tags from SAP and
Maximo matched on a canonical tag key, equipment with unique serials). Lattice knows neither domain.
"""
import pytest

from lattice.store import Invalid, NotFound

HOMELAB = {
    "kinds": {"device": {"label": "Device"}, "service": {"label": "Service"}, "network": {"label": "Network"}},
    "relations": {"connects_to": {"from": ["device"], "to": ["device", "network"]}, "runs_on": {}},
    "identifiers": {"mac": {"normalize": ["lower", "alnum"], "unique": True},
                    "name": {"match": "suggest", "normalize": [["(:\\d{2,5})$", ""], "lower", "alnum"]},
                    "ip": {"match": "lookup"}},
}
PLANT = {
    "strict": True,
    "kinds": {"tag": {}, "equipment": {}},
    "relations": {"installed_at": {"from": ["equipment"], "to": ["tag"], "dated": True}},
    "identifiers": {"tag_key": {"normalize": ["upper", "alnum"]}, "serial": {"normalize": ["upper"], "unique": True}},
    "source_priority": ["sap", "maximo"],
}


def ha_router(**kw):
    return {"key": "dev1", "kind": "device", "name": "Router", "identifiers": {"mac": "AA:BB:CC:00:11:22", "ip": "192.0.2.1"},
            "attributes": {"manufacturer": "eero"}, **kw}


def test_records_resolve_on_write_across_sources(store):
    store.set_ontology("homelab", HOMELAB)
    store.put_records("homelab", [ha_router()], source="ha")
    r = store.put_records("homelab", [{"key": "vm/101", "kind": "device", "name": "router-ping",
                                       "identifiers": [["mac", "aa-bb-cc-00-11-22"]]}], source="ping")
    assert r["added"] == 1 and r["resolve"]["entities"] == 1
    eid = store.lookup("homelab", "ha:dev1")[0]
    assert store.lookup("homelab", "ping:vm/101") == [eid]
    assert store.lookup("homelab", "mac=aabbcc001122") == [eid]
    assert store.lookup("homelab", "ip=192.0.2.1") == [eid]
    e = store.entity("homelab", eid)
    assert e["sources"] == ["ha", "ping"] and len(e["members"]) == 2 and e["attributes"]["manufacturer"] == "eero"


def test_an_unchanged_record_is_not_rewritten_and_replace_removes_the_rest(store):
    store.put_records("homelab", [ha_router(), {"key": "dev2", "name": "Switch"}], source="ha")
    again = store.put_records("homelab", [ha_router()], source="ha", replace=True)
    assert again == {"added": 0, "updated": 0, "unchanged": 1, "removed": 1, "resolve": again["resolve"]}
    assert store.records("homelab")["total"] == 1
    with pytest.raises(Invalid):
        store.put_records("homelab", [ha_router()], replace=True)


def test_a_renamed_key_keeps_its_entity_and_old_refs_still_resolve(store):
    store.put_records("homelab", [ha_router()], source="ha")
    eid = store.lookup("homelab", "ha:dev1")[0]
    store.put_records("homelab", [ha_router(key="dev1-new", previous_keys=["dev1"])], source="ha")
    assert store.lookup("homelab", "ha:dev1-new") == [eid] == store.lookup("homelab", "ha:dev1")
    assert store.records("homelab")["total"] == 1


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
    store.set_ontology("homelab", HOMELAB)
    store.put_records("homelab", [ha_router(), {"key": "sw", "kind": "device", "name": "Switch"}], source="ha")
    store.put_relations("homelab", [{"type": "connects_to", "from": "ha:sw", "to": "ha:dev1"},
                                    {"type": "connects_to", "from": "ha:sw", "to": "ha:missing"}], source="ha")
    iss = store.issues("homelab")
    assert [i["ref"] for i in iss if i["type"] == "dangling"] == ["ha:missing"]
    sw = store.lookup("homelab", "ha:sw")[0]
    n = store.neighbors("homelab", sw)
    assert {e["name"] for e in n["entities"]} == {"Switch", "Router"} and len(n["relations"]) == 1
    # a second source's copy of the router joins it: the relation still points at the one entity
    store.put_records("homelab", [{"key": "r", "kind": "device", "identifiers": {"mac": "aabbcc001122"}}], source="unifi")
    g = store.graph("homelab")
    assert len(g["entities"]) == 2 and len(g["relations"]) == 1


def test_suggestions_decisions_and_merged_ids(store):
    store.set_ontology("homelab", HOMELAB)
    store.put_records("homelab", [{"key": "cam", "kind": "device", "name": "Front Yard Camera", "identifiers": {"name": "Front Yard Camera"}}], source="ha")
    store.put_records("homelab", [{"key": "acc", "kind": "device", "name": "Front Yard Camera:21068",
                                   "identifiers": {"name": "Front Yard Camera:21068"}}], source="homekit")
    s = store.suggestions("homelab")
    assert len(s) == 1 and s[0]["reasons"][0]["identifier"] == "name"
    a, b = store.lookup("homelab", "ha:cam")[0], store.lookup("homelab", "homekit:acc")[0]
    d = store.decide("homelab", a, b, True, by="adam")
    assert d["entity"] in (a, b) and store.entities("homelab")["total"] == 1
    loser = b if d["entity"] == a else a
    e = store.entity("homelab", loser)                 # the merged id still opens the entity
    assert e["id"] == d["entity"] and e["requested"] == loser and loser in e["former_ids"]
    assert store.suggestions("homelab") == []
    # undo it: they split again, and "different" keeps them from being suggested
    store.undecide("homelab", d["id"])
    store.decide("homelab", "ha:cam", "homekit:acc", False)
    assert store.entities("homelab")["total"] == 2 and store.suggestions("homelab") == []
    assert {"mint", "merge", "split"} <= {ev["type"] for ev in store.events("homelab")}


def test_overrides_win_and_survive_a_merge(store):
    store.put_records("homelab", [ha_router()], source="ha")
    eid = store.lookup("homelab", "ha:dev1")[0]
    e = store.set_overrides("homelab", eid, {"name": "Main router", "room": "Office"}, by="adam")
    assert e["name"] == "Main router" and e["attributes"]["room"] == "Office"
    store.put_records("homelab", [{"key": "x", "name": "zz", "identifiers": {"mac": "AA:BB:CC:00:11:22"}}], source="unifi")
    assert store.entity("homelab", eid)["name"] == "Main router"
    e = store.set_overrides("homelab", eid, {"room": None})
    assert "room" not in e["attributes"]


def test_namespaces_are_separate(store):
    store.set_ontology("homelab", HOMELAB)
    store.set_ontology("plant", PLANT)
    store.put_records("homelab", [ha_router()], source="ha")
    store.put_records("plant", [{"key": "dev1", "kind": "tag"}], source="ha")
    assert store.lookup("homelab", "ha:dev1") != store.lookup("plant", "ha:dev1")
    assert [n["name"] for n in store.namespaces()] == ["homelab", "plant"]
    with pytest.raises(NotFound):
        store.ensure_ns("nope", create=False)


def test_export_and_import_keep_ids_decisions_and_overrides(store):
    from lattice.store import Store
    store.set_ontology("homelab", HOMELAB)
    store.put_records("homelab", [ha_router(), {"key": "b", "kind": "device", "name": "Bridge"}], source="ha")
    store.decide("homelab", "ha:dev1", "ha:b", False, why="two boxes")
    eid = store.lookup("homelab", "ha:dev1")[0]
    store.set_overrides("homelab", eid, {"name": "Main router"})
    store.put_relations("homelab", [{"type": "connects_to", "from": "ha:b", "to": "ha:dev1"}], source="ha")
    doc = store.export("homelab")
    other = Store(":memory:")
    other.import_("homelab", doc)
    assert other.lookup("homelab", "ha:dev1") == [eid] and other.entity("homelab", eid)["name"] == "Main router"
    assert other.relations("homelab")["total"] == 1 and len(other.decisions("homelab")) == 1
    with pytest.raises(Invalid):
        other.import_("homelab", doc)


def test_bad_input_says_what_is_wrong(store):
    with pytest.raises(Invalid, match="key"):
        store.put_records("homelab", [{"name": "no key"}], source="ha")
    with pytest.raises(Invalid, match="source"):
        store.put_records("homelab", [{"key": "1"}])
    with pytest.raises(Invalid, match="namespace"):
        store.put_records("Bad NS", [{"key": "1"}], source="ha")
    with pytest.raises(ValueError, match="match"):
        store.set_ontology("homelab", {"identifiers": {"mac": {"match": "maybe"}}})


def test_the_example_ontologies_are_valid(store):
    import os
    import yaml
    root = os.path.join(os.path.dirname(__file__), "..", "examples")
    for name in ("homelab", "plant"):
        with open(os.path.join(root, name, "ontology.yaml")) as f:
            store.set_ontology(name, yaml.safe_load(f))
