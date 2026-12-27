"""Edits by hand: they hold through every load, say who made them, and an undo puts back what was there."""
import json
import random
import time
from datetime import UTC, datetime

import pytest

from lattice.edits import has_ended
from lattice.store import Invalid, NotFound, Store

HOME = {
    "kinds": {"device": {}, "entity": {}, "area": {}, "site": {}},
    "relations": {"part_of": {"from": ["entity"], "to": ["device"], "part": True}, "located_in": {"to": ["area", "site"]},
                  "connects_to": {"from": ["device"], "to": ["device"]}},
    "identifiers": {"mac": {"normalize": ["lower"]}, "ha_entity": {}},
    "hierarchies": {"place": {"label": "Places", "relations": ["located_in"]}},
}
BEACON = "aa:01"


def house() -> list[dict]:
    """Home Assistant and the entity service, which both know an eero Beacon with two entities"""
    ha = {"source": "ha", "records": [
        {"key": "area/guest", "kind": "area", "name": "Guest bedroom"}, {"key": "area/attic", "kind": "area", "name": "Attic"},
        {"key": "device/beacon", "kind": "device", "name": "eero Beacon", "identifiers": {"mac": BEACON}, "attributes": {"model": "Beacon"}},
        {"key": "device/eave", "kind": "device", "name": "Eave lights"},
        {"key": "entity/light", "kind": "entity", "name": "Beacon status light", "identifiers": {"ha_entity": "light.beacon"}},
        {"key": "entity/ping", "kind": "entity", "name": "Beacon ping"}],
        "relations": [
        {"type": "located_in", "from": "ha:device/beacon", "to": "ha:area/guest", "attributes": {"shelf": "low"}},
        {"type": "part_of", "from": "ha:entity/light", "to": "ha:device/beacon"},
        {"type": "part_of", "from": "ha:entity/ping", "to": "ha:device/beacon"}]}
    svc = {"source": "svc", "records": [{"key": "beacon", "kind": "device", "name": "Beacon", "identifiers": {"mac": BEACON.upper()}},
                                        {"key": "eero", "kind": "device", "name": "eero Max 7"}],
           "relations": [{"type": "connects_to", "from": "svc:beacon", "to": "svc:eero"},
                         {"type": "connects_to", "from": "ha:device/eave", "to": f"mac={BEACON}"}]}
    return [ha, svc]


@pytest.fixture
def home(store):
    store.set_ontology("h", HOME)
    store.sync("h", house())
    return store


def seen(S: Store) -> dict:
    """what a client reads of the namespace, without the ids of relations and the edits themselves"""
    ents = {e["id"]: S.entity("h", e["id"]) for e in S.entities("h", limit=1000)["entities"]}
    for e in ents.values():
        e.pop("updated"), e["members"].sort(key=lambda m: m["ref"])
        for r in e["relations"]:
            r.pop("id"), r.pop("at", None)
        e["relations"].sort(key=lambda r: json.dumps(r, sort_keys=True))
        e["values"] = {k: {**v, "said": sorted(v["said"], key=str)} for k, v in e["values"].items()}
    return {"entities": ents, "issues": [{k: v for k, v in i.items() if k != "relation"} for i in S.issues("h")], "retired": S.edits.retired("h")}


def test_retiring_the_beacon_for_good(home):
    beacon, light, eave = (home.resolve_one("h", r) for r in ("svc:beacon", "ha:entity/light", "ha:device/eave"))
    before = seen(home)
    plan = home.edits.make("h", [{"do": "retire", "thing": beacon}], dry_run=True)
    assert seen(home) == before and home.edits.listed("h")["total"] == 0
    out = home.edits.make("h", [{"do": "retire", "thing": beacon}], by="adam", why="replaced by an eero Max 7")
    (did,) = out["changes"]
    assert plan["changes"] == out["changes"] and plan["id"] is None
    assert sorted(p["name"] for p in did["parts"]) == ["Beacon ping", "Beacon status light"]
    assert sorted((r["way"], r["type"], r["name"]) for r in did["relations"]) == [
        ("in", "connects_to", "Eave lights"), ("out", "connects_to", "eero Max 7"), ("out", "located_in", "Guest bedroom")]
    assert home.lookup("h", f"mac={BEACON}") == home.lookup("h", light) == []
    assert home.issues("h") == []                         # what still points at it isn't a mistake to fix
    # the next loads, whole ones too, don't bring it back, and Lattice says that its sources still send it
    r = home.sync("h", house())
    assert r["sources"]["ha"]["records"]["held_back"] == 3 and home.lookup("h", beacon) == []
    assert home.sync("h", house(), dry_run=True)["events"] == {}
    gone = {g["name"]: g for g in home.edits.retired("h")}
    assert gone["eero Beacon"]["still_sent"] == ["ha:device/beacon", "svc:beacon"] and gone["eero Beacon"]["by"] == "adam"
    assert gone["eero Beacon"]["attributes"] == {"model": "Beacon"} and len(gone["eero Beacon"]["relations"]) == 3
    # its history stays
    with pytest.raises(NotFound, match="by adam on .*replaced by an eero Max 7"):
        home.entity("h", beacon)
    assert [e["type"] for e in home.events("h", entity=beacon)] == ["mint", "retire"]
    assert home.events("h", entity=beacon)[-1]["cause"]["why"] == "replaced by an eero Max 7"
    assert not [r for r in home.entity("h", eave)["relations"] if r["to_entity"]]
    # the source lets go of it, and then an undo brings all of it back, as the same things
    ha, svc = house()
    home.sync("h", [{**ha, "records": [x for x in ha["records"] if x["key"] != "entity/ping"]}, svc])
    assert {g["name"]: bool(g["still_sent"]) for g in home.edits.retired("h")}["Beacon ping"] is False
    home.edits.undo("h", out["id"], by="adam")
    assert seen(home)["entities"].keys() == before["entities"].keys() and home.resolve_one("h", "ha:entity/light") == light
    assert home.edits.retired("h") == [] and home.edits.listed("h")["edits"][0]["undone_by"] == "adam"


def test_a_part_of_something_that_stays_is_not_retired(home):
    home.put_relations("h", [{"type": "part_of", "from": "ha:entity/ping", "to": "ha:device/eave"}], source="more")
    out = home.edits.make("h", [{"do": "retire", "thing": "svc:beacon"}])
    assert [p["name"] for p in out["changes"][0]["parts"]] == ["Beacon status light"]
    home.edits.undo("h", out["id"])
    assert home.edits.make("h", [{"do": "retire", "thing": "svc:beacon", "parts": False}])["changes"][0]["parts"] == []
    assert home.resolve_one("h", "ha:entity/light")


def test_a_part_of_two_things_goes_when_both_do(home):
    home.put_relations("h", [{"type": "part_of", "from": "ha:entity/ping", "to": "ha:device/eave"}], source="more")
    both = [{"do": "retire", "thing": "svc:beacon"}, {"do": "retire", "thing": "ha:device/eave"}]
    for changes in (both, both[::-1]):
        out = home.edits.make("h", changes)["changes"]
        assert "Beacon ping" not in [p["name"] for p in out[0]["parts"]]        # the other one still stays then
        assert "Beacon ping" in [p["name"] for p in out[1]["parts"]]
        assert home.lookup("h", "ha:entity/ping") == []
        home.edits.undo("h", home.edits.listed("h")["edits"][0]["id"])


def test_a_part_that_moved_goes_with_where_it_is_now(home):
    def moved(end):
        home.put_relations("h", [{"type": "part_of", "from": "ha:entity/ping", "to": "ha:device/eave", "valid_to": end}], source="more")

    def goes(ref):
        out = home.edits.make("h", [{"do": "retire", "thing": ref}], dry_run=True)["changes"][0]
        return "Beacon ping" in [p["name"] for p in out["parts"]]
    moved("2020-01-01")
    assert goes("svc:beacon") and not goes("ha:device/eave")      # it left the eave lights long ago
    moved("2999-01-01")
    assert not goes("svc:beacon")                                 # and still is a part of them until then


def test_a_part_stays_while_a_load_of_its_other_place_waits(home):
    home.put_relations("h", [{"type": "part_of", "from": "ha:entity/ping", "to": "ha:device/eave"}], source="more")
    home.delete_record("h", "ha", "device/eave", resolve=False)
    home.put_records("h", [{"key": "device/eave", "kind": "device", "name": "Eave lights"}], source="ha", resolve=False)
    out = home.edits.make("h", [{"do": "retire", "thing": "svc:beacon"}])["changes"][0]
    assert [p["name"] for p in out["parts"]] == ["Beacon status light"]


def test_when_an_end_date_has_passed():
    now = datetime(2026, 12, 27, 0, 37, tzinfo=UTC)
    for over in ("2026-12-27", "2026-12-26T23:59", "2026-12-27T01:00+02:00", "2026-12-27T00:00:00Z", "2025", "2026-11"):
        assert has_ended(over, now), over
    for not_yet in (None, "", " ", "2026-12-28", "2026-12-27 06:37", "2026-12-26T20:37:38-10:00", "12/31/2999", "2026", "2026-12"):
        assert not has_ended(not_yet, now), not_yet


def test_a_set_aside_record_its_source_renames_stays_away_and_comes_back(home):
    out = home.edits.make("h", [{"do": "retire", "thing": "ha:entity/ping"}])
    home.put_records("h", [{"key": "entity/rtt", "previous_keys": ["entity/ping"], "kind": "entity", "name": "Beacon round trip"}], source="ha")
    assert home.lookup("h", "ha:entity/rtt") == []
    home.edits.undo("h", out["id"])
    assert home.entity("h", home.resolve_one("h", "ha:entity/rtt"))["name"] == "Beacon round trip"


def test_a_value_says_where_it_comes_from(home):
    eid = home.resolve_one("h", "svc:beacon")
    assert home.entity("h", eid)["values"]["model"]["source"] == "ha"
    out = home.edits.make("h", [{"do": "set", "thing": eid, "fields": {"model": "Beacon 1", "note": "by the window"}}], by="ana")
    assert out["changes"][0]["fields"] == {"model": {"was": "Beacon", "now": "Beacon 1"}, "note": {"was": None, "now": "by the window"}}
    home.sync("h", house())
    v = home.entity("h", eid)["values"]
    assert (v["model"]["source"], v["model"]["by"], v["model"]["value"]) == ("hand", "ana", "Beacon 1")
    assert [(s["source"], s["value"]) for s in v["model"]["said"]] == [("ha", "Beacon")] and v["note"]["said"] == []
    assert home.edits.make("h", [{"do": "set", "thing": eid, "fields": {"model": "Beacon 1"}}])["id"] is None      # so already
    assert home.edits.make("h", [{"do": "set", "thing": eid, "fields": {"model": None}}])["changes"][0]["fields"]["model"]["now"] == "Beacon"


def test_a_value_that_came_with_a_merge_shows_and_clears(store):
    store.put_records("h", [{"key": "1", "name": "a"}, {"key": "2", "name": "b"}], source="x")
    one, two = store.lookup("h", "x:1")[0], store.lookup("h", "x:2")[0]
    store.set_overrides("h", one, {"room": "Attic"}, by="ana")
    store.set_overrides("h", two, {"room": "Cellar"}, by="bo")
    live = store.decide("h", one, two, True)["entity"]
    assert store.entity("h", live)["overrides"]["room"]["value"] == store.entity("h", live)["attributes"]["room"]
    e = store.set_overrides("h", live, {"room": None})
    assert "room" not in e["attributes"] and e["overrides"] == {}
    store.edits.undo("h", store.edits.listed("h")["edits"][0]["id"])
    assert "room" in store.entity("h", live)["overrides"]


def test_undoing_a_value_after_its_thing_merged(store):
    store.set_ontology("h", HOME)
    a, b = {"key": "a", "kind": "device", "name": "A", "identifiers": {"mac": BEACON}}, {"key": "b", "kind": "device", "name": "B"}
    store.sync("h", [{"source": "x", "records": [a]}, {"source": "y", "records": [b]}])
    one, two = store.lookup("h", "x:a")[0], store.lookup("h", "y:b")[0]
    store.set_overrides("h", two, {"route": "R7"}, by="ana")
    store.sync("h", [{"source": "y", "records": [b | {"identifiers": {"mac": BEACON}}]}])     # they were one thing all along
    assert store.follow("h", two) == one and store.entity("h", one)["attributes"]["route"] == "R7"
    store.edits.undo("h", store.edits.listed("h")["edits"][0]["id"])
    e = store.entity("h", one)
    assert "route" not in e["attributes"] and e["overrides"] == {}


def test_a_thing_and_its_relations_in_one_edit(home):
    out = home.edits.make("h", [
        {"do": "add", "kind": "device", "name": "Switch 1", "key": "sw", "attributes": {"ports": 8}},
        {"do": "relate", "type": "located_in", "from": "hand:sw", "to": "ha:area/attic", "valid_from": "2026-12-01"},
        {"do": "relate", "type": "connects_to", "from": "hand:sw", "to": "svc:eero"}], by="ana")
    sw = out["changes"][0]["thing"]
    home.sync("h", house())
    e = home.entity("h", sw)
    assert e["name"] == "Switch 1" and {(r["type"], r["to_name"], r["by"]) for r in e["relations"]} == {
        ("located_in", "Attic", "ana"), ("connects_to", "eero Max 7", "ana")}
    again = home.edits.make("h", [{"do": "relate", "type": "connects_to", "from": sw, "to": "svc:eero"}])
    assert again["id"] is None and again["changes"][0]["already"]
    like = home.edits.make("h", [{"do": "add", "kind": "device", "name": "switch 1"}], dry_run=True)
    assert like["warnings"] == [f"there is already 1 called switch 1: {sw}"] and like["changes"][0]["ref"] == "hand:switch-1"
    home.edits.undo("h", out["id"])
    assert home.lookup("h", sw) == [] and home.issues("h") == []


def test_undoing_a_thing_others_were_related_to_since_is_refused(home):
    out = home.edits.make("h", [{"do": "add", "kind": "device", "name": "Switch"}])
    home.edits.make("h", [{"do": "relate", "type": "connects_to", "from": "ha:device/eave", "to": "hand:switch"}])
    with pytest.raises(Invalid, match="1 relation added by hand since"):
        home.edits.undo("h", out["id"])
    assert home.resolve_one("h", "hand:switch")


def rel(S: Store, ref: str, rtype: str) -> dict:
    return next(r for r in S.entity("h", S.resolve_one("h", ref))["relations"] if r["type"] == rtype)


def test_a_corrected_relation_holds_and_goes_back_to_what_the_source_says_now(home):
    r = rel(home, "svc:beacon", "located_in")
    out = home.edits.make("h", [{"do": "correct", "relation": r["id"], "attributes": {"shelf": "high", "side": "left"}, "valid_to": "2026-12-26"}],
                          by="ana")
    assert out["changes"][0]["fields"]["shelf"] == {"was": "low", "now": "high"}
    ha, svc = house()
    ha["relations"][0]["attributes"] = {"shelf": "middle", "hook": 2}
    assert home.sync("h", [ha, svc])["sources"]["ha"]["relations"]["updated"] == 1
    assert home.sync("h", [ha, svc])["sources"]["ha"]["relations"]["unchanged"] == 3
    r = rel(home, "svc:beacon", "located_in")
    assert r["attributes"] == {"shelf": "high", "side": "left", "hook": 2} and r["valid_to"] == "2026-12-26"
    assert r["corrected"]["by"] == "ana" and r["corrected"]["said"]["attributes"] == {"shelf": "middle", "hook": 2}
    home.edits.make("h", [{"do": "restore", "relation": r["id"]}])
    r = rel(home, "svc:beacon", "located_in")
    assert r["attributes"] == {"shelf": "middle", "hook": 2} and not r["valid_to"] and "corrected" not in r


def test_a_relation_taken_away_stays_away_until_it_is_put_back(home):
    r = rel(home, "svc:beacon", "located_in")
    out = home.edits.make("h", [{"do": "unrelate", "relation": r["id"]},
                                {"do": "relate", "type": "located_in", "from": "svc:beacon", "to": "ha:area/attic"}], by="ana")
    assert out["warnings"] == []                          # a move: it is in one place, not two
    home.sync("h", house())
    e = home.entity("h", home.resolve_one("h", "svc:beacon"))
    assert [x["to_name"] for x in e["relations"] if x["type"] == "located_in"] == ["Attic"]
    assert [(x["source"], x["to"]["name"], x["by"]) for x in e["taken_away"]] == [("ha", "Guest bedroom", "ana")]
    home.sync("h", [{"source": "ha", "relations": []}, {"source": "svc", "relations": []}])
    assert home.entity("h", e["id"])["taken_away"] == []
    home.sync("h", house())
    out = home.edits.make("h", [{"do": "restore", "relation": {"source": "ha", "key": r["key"]}}])
    assert out["warnings"] == [] and len([x for x in home.entity("h", e["id"])["relations"] if x["type"] == "located_in"]) == 2


def test_a_relation_added_by_hand_follows_its_thing_when_a_record_goes(home):
    home.edits.make("h", [{"do": "relate", "type": "connects_to", "from": "svc:beacon", "to": "ha:device/eave"}])
    beacon = home.resolve_one("h", "svc:beacon")
    ha, svc = house()
    for gone, stays in ((ha, svc), (svc, ha)):
        home.sync("h", [{**gone, "records": [x for x in gone["records"] if "eacon" not in x["name"]]}, stays])
        assert home.resolve_one("h", stays["source"] + (":beacon" if stays is svc else ":device/beacon")) == beacon
        assert any(r["source"] == "hand" for r in home.entity("h", beacon)["relations"])


def test_what_is_refused(home):
    def no(change, says):
        before = seen(home)
        with pytest.raises((Invalid, NotFound), match=says):
            home.edits.make("h", [{"do": "set", "thing": "svc:eero", "fields": {"x": 1}}, change])
        assert seen(home) == before and home.edits.listed("h")["total"] == 0
    no({"do": "relate", "type": "part_of", "from": "svc:beacon", "to": "ha:area/attic"}, "part_of goes from entity to device, not from device")
    no({"do": "relate", "type": "connects_to", "from": "svc:beacon", "to": "ha:device/beacon"}, "two different things")
    no({"do": "relate", "type": "located_in", "from": "svc:beacon", "to": "ha:area/attic", "valid_from": "yesterday"}, "a date")
    no({"do": "correct", "relation": 1}, "nothing to correct")
    no({"do": "correct", "relation": 999, "valid_to": "2026"}, "no relation 999")
    no({"do": "set", "thing": "ha:nobody", "fields": {"x": 1}}, r"changes\[1\]: ha:nobody names no entity")
    no({"do": "paint"}, "do: one of set")
    with pytest.raises(Invalid, match="people added here"):
        home.put_records("h", [], source="hand", replace=True)
    with pytest.raises(Invalid, match="people added here"):
        home.sync("h", [{"source": "hand", "records": []}], dry_run=True)


def test_an_undo_waits_for_the_later_edit_of_the_same_value(home):
    a, b = (home.edits.make("h", [{"do": "set", "thing": "svc:eero", "fields": {"room": r}}], by="ana")["id"] for r in ("Attic", "Hall"))
    with pytest.raises(Invalid, match=f"room on lt-.* was changed again since. Take edit {b} back first"):
        home.edits.undo("h", a)
    home.edits.undo("h", b)
    assert home.entity("h", home.resolve_one("h", "svc:eero"))["attributes"]["room"] == "Attic"
    home.edits.undo("h", a)
    with pytest.raises(Invalid, match="taken back already"):
        home.edits.undo("h", a)


def test_an_export_carries_every_edit(home):
    home.edits.make("h", [{"do": "retire", "thing": "svc:beacon"}], by="ana", why="gone")
    home.edits.make("h", [{"do": "set", "thing": "svc:eero", "fields": {"room": "Hall"}}], by="ana")
    home.edits.make("h", [{"do": "add", "kind": "device", "name": "Switch"},
                          {"do": "relate", "type": "located_in", "from": "hand:switch", "to": "ha:area/attic"}], by="ana")
    r = rel(home, "hand:switch", "located_in")
    home.put_relations("h", [{"type": "connects_to", "from": "ha:device/eave", "to": "svc:eero"}], source="more")
    home.edits.make("h", [{"do": "unrelate", "relation": rel(home, "svc:eero", "connects_to")["id"]}])
    before = seen(home)
    other = Store(":memory:")
    other.import_("h", json.loads(json.dumps(home.export("h"))))
    after = seen(other)
    for s in (before, after):                             # when it was loaded isn't in a copy, and an edit has another number
        for e in s["entities"].values():
            e.pop("created"), [x.pop("at") for x in e["taken_away"]]
        for g in s["retired"]:
            g.pop("edit")
    assert after["entities"] == before["entities"] and after["retired"] == before["retired"] and r["by"] == "ana"
    for e in other.edits.listed("h")["edits"]:
        other.edits.undo("h", e["id"])
    assert other.resolve_one("h", "svc:beacon") and other.lookup("h", "hand:switch") == []


def renamed(old: str, new: str, batches: list[dict]) -> list[dict]:
    """what the sources send once ha calls a record by another key"""
    out = json.loads(json.dumps(batches).replace(f'"ha:{old}"', f'"ha:{new}"'))
    for r in out[0]["records"]:
        if r["key"] == old:
            r.update(key=new, previous_keys=[old])
    return out


@pytest.mark.parametrize("how", ["sync", "svc first", "one at a time", "records later", "not all"])
def test_a_correction_holds_when_a_record_at_its_end_is_renamed(home, how):
    """a relation without a key of its own gets another one then"""
    out = home.edits.make("h", [
        {"do": "unrelate", "relation": rel(home, "ha:entity/light", "part_of")["id"]},
        {"do": "correct", "relation": rel(home, "svc:beacon", "located_in")["id"], "attributes": {"shelf": "HIGH"}},
        {"do": "unrelate", "relation": next(r["id"] for r in home.relations("h")["relations"] if r["from"] == "ha:device/eave")}], by="ana")
    ha, svc = renamed("device/eave", "device/e1", renamed("device/beacon", "device/b1", house()))
    for _ in range(2):
        if how in ("sync", "svc first"):
            home.sync("h", [ha, svc] if how == "sync" else [svc, ha])
        elif how == "records later":
            for b in (svc, ha):
                home.put_relations("h", b["relations"], source=b["source"], replace=True)
            home.put_records("h", ha["records"], source="ha", replace=True)
        else:
            for b in (ha, svc):
                home.put_records("h", b["records"], source=b["source"], replace=how != "not all")
                home.put_relations("h", b["relations"], source=b["source"], replace=how != "not all")
        light, beacon = (home.entity("h", home.resolve_one("h", r)) for r in ("ha:entity/light", "ha:device/b1"))
        assert light["relations"] == [] and [t["to"]["thing"] for t in light["taken_away"]] == [beacon["id"]]
        assert [r["attributes"] for r in beacon["relations"] if r["type"] == "located_in"] == [{"shelf": "HIGH"}]
        assert not [r for r in beacon["relations"] if r["from_name"] == "Eave lights"]
    home.edits.undo("h", out["id"])
    plain = Store(":memory:")
    plain.set_ontology("h", HOME)
    plain.sync("h", [ha, svc])

    def rels(s):
        return {(r["source"], r["key"], json.dumps(r["attributes"])) for r in s.relations("h")["relations"]}
    left = {k for k in rels(home) if "entity/ping|ha:device/beacon" in k[1]} if how == "not all" else set()       # no load says it is gone
    assert rels(home) - left == rels(plain)


def test_one_of_two_relations_between_the_same_things_is_not_the_other(home):
    two = [{"type": "connects_to", "key": k, "from": "ha:device/eave", "to": "svc:eero"} for k in ("port1", "port2")]
    home.put_relations("h", two, source="lan", replace=True)
    home.edits.make("h", [{"do": "unrelate", "relation": home.q("SELECT id FROM relation WHERE rkey='port1'")[0]["id"]}])
    home.sync("h", renamed("device/eave", "device/e1", house()))
    home.put_relations("h", [{**two[1], "from": "ha:device/e1"}], source="lan", replace=True)
    assert [r["key"] for r in home.relations("h")["relations"] if r["source"] == "lan"] == ["port2"]


def test_a_retired_thing_its_source_renames_comes_back_as_itself(home):
    eave = home.resolve_one("h", "ha:device/eave")
    home.edits.make("h", [{"do": "set", "thing": eave, "fields": {"room": "Porch"}},
                          {"do": "relate", "type": "located_in", "from": eave, "to": "ha:area/attic"}])
    home.put_records("h", [{"key": "lamp", "kind": "device", "name": "Eave"}], source="svc")
    home.decide("h", "ha:device/eave", "svc:lamp", True)
    _, svc = now = renamed("device/eave", "device/e2", house())
    svc["records"].append({"key": "lamp", "kind": "device", "name": "Eave"})
    out = home.edits.make("h", [{"do": "retire", "thing": eave}])
    for _ in range(2):
        home.sync("h", now)
        assert home.lookup("h", "ha:device/e2") == []
    home.edits.undo("h", out["id"])
    e = home.entity("h", eave)
    assert {m["ref"] for m in e["members"]} == {"ha:device/e2", "svc:lamp"} and e["attributes"]["room"] == "Porch"
    assert {r["type"] for r in e["relations"]} == {"located_in", "connects_to"} and home.issues("h") == []


def test_a_record_that_is_here_is_not_held_back_for_a_key_it_had(home):
    home.edits.make("h", [{"do": "retire", "thing": "ha:entity/ping"}])
    now = house()
    now[0]["records"][3].update(name="Eave lamps", previous_keys=["entity/ping"])
    assert home.sync("h", now, dry_run=True)["sources"]["ha"]["records"] == home.sync("h", now)["sources"]["ha"]["records"]
    assert home.entity("h", home.resolve_one("h", "ha:device/eave"))["name"] == "Eave lamps"


@pytest.mark.parametrize("same_load", [True, False])
@pytest.mark.parametrize("first", ["the new one", "the retired one"])
def test_a_retired_records_key_names_another_thing(home, first, same_load):
    """its source renames it, and gives its old key to a thing that is here"""
    ping, eave = home.resolve_one("h", "ha:entity/ping"), home.resolve_one("h", "ha:device/eave")
    home.put_records("h", [{"key": "lamp", "kind": "device", "name": "Eave"}], source="more")
    out = home.edits.make("h", [{"do": "retire", "thing": ping}])
    retired = renamed("entity/ping", "entity/rtt", house())
    if not same_load:
        home.sync("h", retired)
    both = json.loads(json.dumps(retired).replace("device/eave", "entity/ping"))
    recs = both[0]["records"]
    recs[3]["previous_keys"] = ["device/eave"]
    if first == "the retired one":
        recs.reverse()
    for n in range(3):
        plan = home.sync("h", both, dry_run=True)
        assert plan["events"] == {} and plan["sources"]["ha"]["records"] == home.sync("h", both)["sources"]["ha"]["records"]
        if n == 0:
            assert home.resolve_one("h", "ha:entity/ping") == eave
            eave = home.decide("h", "ha:entity/ping", "more:lamp", True)["entity"]        # either id can be the one that stays
        assert home.resolve_one("h", "ha:entity/ping") == eave == home.resolve_one("h", "more:lamp")
        assert [g["records"] for g in home.edits.retired("h")] == [["ha:entity/rtt"]]
    both[0]["records"] = [r for r in recs if r["key"] != "entity/ping"]        # that thing goes: the retired one isn't it
    for _ in range(2):
        home.sync("h", both)
        assert not home.lookup("h", "ha:entity/rtt") and [g["records"] for g in home.edits.retired("h")] == [["ha:entity/rtt"]]
    home.edits.undo("h", out["id"])
    assert home.resolve_one("h", "ha:entity/rtt") == ping and home.resolve_one("h", "more:lamp") == eave


@pytest.mark.parametrize("seed", range(60))
def test_random_renames_never_bring_a_retired_thing_back(seed):
    """a source renames, drops, sends again and reuses keys, a few at once and in any order"""
    rnd = random.Random(seed)
    S = Store(":memory:")
    S.set_ontology("h", {"identifiers": {"serial": {}}})
    keys = {f"t{n}": f"k{n}" for n in range(5)}       # a thing -> the key its source has for it now
    prev: dict[str, list] = {t: [] for t in keys}
    out: set[str] = set()                             # what is retired
    ids: dict[str, str] = {}

    def load(first=None):
        recs = [{"key": k, "name": t, "previous_keys": prev[t][-1:]} for t, k in keys.items()]
        if first:                                     # of two that are here, the one that leaves the key comes first (#105)
            recs.sort(key=lambda r: r["name"] != first)
        else:
            rnd.shuffle(recs)
        plan = S.sync("h", [{"source": "s", "records": recs}], dry_run=True)
        did = S.sync("h", [{"source": "s", "records": recs}], force=True)
        assert plan["sources"]["s"]["records"].get("held_back") == did["sources"]["s"]["records"].get("held_back")
    load()
    for _ in range(12):
        ids = {t: S.resolve_one("h", f"s:{k}") for t, k in keys.items() if t not in out}
        first = None
        what = rnd.choice(["retire", "rename", "rename", "shift", "new", "same"])
        if what == "retire" and ids:
            t = rnd.choice(sorted(ids))
            S.edits.make("h", [{"do": "retire", "thing": ids[t]}])
            out.add(t)
        elif what == "rename":
            t = rnd.choice(sorted(keys))
            prev[t].append(keys[t])
            keys[t] = f"n{rnd.random()}"
        elif what == "shift":                         # one gets a new key, and another the one it had
            a, b = rnd.sample(sorted(keys), 2)
            prev[a].append(keys[a])
            prev[b].append(keys[b])
            keys[a], keys[b] = f"n{rnd.random()}", keys[a]
            first = a if not {a, b} & out else None
        elif what == "new":                           # on a key that is free again
            t, free = f"t{len(prev)}", sorted({p for ps in prev.values() for p in ps} - set(keys.values()))
            keys[t], prev[t] = rnd.choice(free or [f"n{rnd.random()}"]), []
        load(first)
        names = sorted(e["name"] for e in S.entities("h")["entities"])
        assert names == sorted(set(keys) - out), what
        assert sorted(g["name"] for g in S.edits.retired("h")) == sorted(out), what
        assert {t: i for t, i in ids.items() if t not in out} == {t: S.resolve_one("h", f"s:{keys[t]}") for t in ids if t not in out}, what


def test_a_retired_record_renamed_twice_in_one_load(home):
    ping = home.resolve_one("h", "ha:entity/ping")
    out = home.edits.make("h", [{"do": "retire", "thing": ping}])
    home.put_records("h", [{"key": f"p{n}", "previous_keys": [was], "kind": "entity", "name": "Beacon ping"}
                           for n, was in ((1, "entity/ping"), (2, "p1"))], source="ha")
    assert home.edits.retired("h")[0]["records"] == ["ha:p2"]
    home.edits.undo("h", out["id"])
    assert home.resolve_one("h", "ha:p2") == ping


def test_undoing_a_restore_after_a_rename(home):
    home.edits.make("h", [{"do": "unrelate", "relation": rel(home, "svc:beacon", "located_in")["id"]}])
    out = home.edits.make("h", [{"do": "restore", "relation": {"source": "ha", "key": "located_in|ha:device/beacon|ha:area/guest"}}])
    home.sync("h", renamed("device/beacon", "device/b1", house()))
    home.edits.undo("h", out["id"])
    e = home.entity("h", home.resolve_one("h", "svc:beacon"))
    assert "located_in" not in {r["type"] for r in e["relations"]} and len(e["taken_away"]) == 1
    home.edits.undo("h", home.edits.listed("h")["edits"][1]["id"])
    assert rel(home, "svc:beacon", "located_in")


def test_retiring_a_thing_and_its_part_in_any_order(home):
    for refs in (["svc:beacon", "ha:entity/light"], ["ha:entity/light", f"mac={BEACON}", "ha:device/beacon"]):
        out = home.edits.make("h", [{"do": "retire", "thing": r} for r in refs])
        assert len(home.edits.retired("h")) == 3
        assert home.edits.make("h", [{"do": "retire", "thing": "svc:beacon"}])["id"] is None      # so already
        home.edits.undo("h", out["id"])
        assert home.edits.retired("h") == []


def test_a_relation_that_names_an_identifier_or_an_id_does_not_stop_a_load(home):
    eave = home.resolve_one("h", "ha:device/eave")
    home.put_relations("h", [{"type": "connects_to", "from": "svc:eero", "to": "serial=SN9"},
                             {"type": "connects_to", "from": "svc:eero", "to": eave}], source="hand")
    home.edits.make("h", [{"do": "retire", "thing": eave}])
    home.sync("h", house())
    assert [i["ref"] for i in home.issues("h")] == ["serial=SN9"]


def test_undoing_an_unrelate_after_the_record_it_named_is_gone(home):
    home.edits.make("h", [{"do": "relate", "type": "connects_to", "from": "svc:beacon", "to": "ha:device/eave"}])
    out = home.edits.make("h", [{"do": "unrelate", "relation": next(r["id"] for r in home.relations("h")["relations"] if r["source"] == "hand")}])
    ha, svc = house()
    home.sync("h", [ha, {**svc, "records": svc["records"][1:], "relations": svc["relations"][1:]}])
    home.edits.undo("h", out["id"])
    assert any(r["source"] == "hand" for r in home.entity("h", home.resolve_one("h", "ha:device/beacon"))["relations"])


@pytest.mark.parametrize("seed", range(12))
def test_undoing_every_edit_gives_back_what_the_sources_say(seed):
    """random edits between random loads, then every one undone, newest first: as if nobody had edited anything"""
    rnd = random.Random(seed)
    S, plain = Store(":memory:"), Store(":memory:")
    for s in (S, plain):
        s.set_ontology("h", {**HOME, "source_priority": ["ha", "svc"], "relations": {k: {x: y for x, y in v.items() if x == "part"} for k, v in HOME["relations"].items()}})
    for n in range(25):
        if n == 0 or rnd.random() < .3:
            now = house()
            for b in now:
                if n and rnd.random() < .6:
                    b["records"] = [r for r in b["records"] if rnd.random() < .8]
                    b["relations"] = [{**r, "attributes": {"n": rnd.randrange(3)}} for r in b["relations"] if rnd.random() < .8]
            for s in (S, plain):
                s.sync("h", now, force=True)
            continue
        ents = [e["id"] for e in S.entities("h")["entities"]]
        rels = [r["id"] for r in S.relations("h")["relations"]]
        if not ents:
            continue
        a, b = rnd.choice(ents), rnd.choice(ents)
        change = rnd.choice([
            {"do": "set", "thing": a, "fields": {rnd.choice(["name", "room"]): rnd.choice(["x", "y", None])}},
            {"do": "add", "name": rnd.choice(["New", "Newer"]), "kind": "device"},
            {"do": "relate", "type": "connects_to", "from": a, "to": b}, {"do": "retire", "thing": a},
            *([{"do": "unrelate", "relation": rnd.choice(rels)},
               {"do": "correct", "relation": rnd.choice(rels), "attributes": {"n": rnd.choice([7, None])}, "valid_from": "2026"}] if rels else [])])
        try:
            S.edits.make("h", [change], by="ana")
        except Invalid as e:
            assert "two different" in str(e)
    for e in S.edits.listed("h", limit=1000)["edits"]:
        S.edits.undo("h", e["id"])
    S.sync("h", now, force=True)

    def flat(s):
        ref = {r["entity"]: r["ref"] for r in s.records("h")["records"]}
        return ({r["ref"]: (r["kind"], r["name"]) for r in s.records("h")["records"]},
                {(r["source"], r["key"], json.dumps(r["attributes"]), r["valid_from"], ref.get(r["from_entity"]), ref.get(r["to_entity"]))
                 for r in s.relations("h")["relations"]},
                {(e["name"], json.dumps(e["attributes"])) for e in s.entities("h")["entities"]},
                len([i for i in s.issues("h") if i["type"] == "dangling"]))
    assert flat(S) == flat(plain)


def test_what_a_form_offers(home):
    home.edits.make("h", [{"do": "set", "thing": "svc:eero", "fields": {"model": "Max 7", "room": "Hall"}}])
    assert home.edits.fields("h", kind="device") == [{"field": "model", "used": 2, "values": ["Beacon", "Max 7"]},
                                                     {"field": "room", "used": 1, "values": ["Hall"]}]
    assert home.edits.fields("h", rtype="located_in") == [{"field": "shelf", "used": 1, "values": ["low"]}]


def test_a_move_in_one_edit_is_not_two_places(home):
    beacon, attic = home.resolve_one("h", "svc:beacon"), home.resolve_one("h", "ha:area/attic")
    old = next(r for r in home.entity("h", beacon)["relations"] if r["type"] == "located_in")
    there = {"do": "relate", "type": "located_in", "from": beacon, "to": attic}
    assert "2 places" in home.edits.make("h", [there], dry_run=True)["warnings"][0]
    assert home.edits.make("h", [there, {"do": "correct", "relation": old["id"], "valid_to": "2026-12-01"}])["warnings"] == []


def test_what_is_retired_is_quick_to_list(store):
    """what the edit did was read again for every record: 2,000 things took a gigabyte"""
    n = 3000
    store.sync("h", [{"source": "a", "records": [{"key": str(i), "kind": "well", "name": f"W-{i}"} for i in range(n)],
                      "relations": [{"type": "next_to", "from": f"a:{i}", "to": f"a:{i + 1}"} for i in range(n - 1)]}])
    store.edits.make("h", [{"do": "retire", "thing": store.resolve_one("h", f"a:{i}")} for i in range(1, n)])
    start = time.perf_counter()
    gone = store.edits.retired("h")
    assert len(gone) == n - 1 and gone[0]["relations"] and time.perf_counter() - start < 2


def test_only_the_kinds_the_ontology_lists_are_parts(home):
    onto = {**HOME, "relations": {**HOME["relations"], "part_of": {"from": ["entity", "area"], "to": ["device", "site"], "part": ["entity"]}}}
    home.set_ontology("h", onto)
    home.sync("h", [*house(), {"source": "plan", "records": [{"key": "house", "kind": "site", "name": "House"}, {"key": "door", "kind": "entity", "name": "Door"}],
                               "relations": [{"type": "part_of", "from": "ha:area/attic", "to": "plan:house"},
                                             {"type": "part_of", "from": "plan:door", "to": "plan:house"}]}])
    out = home.edits.make("h", [{"do": "retire", "thing": "plan:house"}])["changes"][0]
    assert [p["name"] for p in out["parts"]] == ["Door"] and [(r["way"], r["name"]) for r in out["relations"]] == [("in", "Attic")]
    assert len(home.edits.make("h", [{"do": "retire", "thing": "svc:beacon"}])["changes"][0]["parts"]) == 2
    home.edits.undo("h", 1)
    out = home.edits.make("h", [{"do": "set", "thing": "plan:door", "fields": {"kind": "area"}}, {"do": "set", "thing": "ha:area/attic", "fields": {"kind": "entity"}},
                                {"do": "retire", "thing": "plan:house"}])          # a kind set in the same edit counts
    assert [p["name"] for p in out["changes"][2]["parts"]] == ["Attic"]
    home.set_ontology("h", {**onto, "relations": {"part_of": {"from": [], "part": ["entity"]}}})       # no kinds listed: any
    for wrong in ("entity", [1], ["device"]):
        with pytest.raises(ValueError, match="relations.part_of.part"):
            home.set_ontology("h", {**onto, "relations": {"part_of": {**onto["relations"]["part_of"], "part": wrong}}})


def test_a_big_edit_is_quick_to_take_back(store):
    """every record put back read all that is set aside: 10,000 things took 48 seconds"""
    n = 6000
    store.sync("h", [{"source": "a", "records": [{"key": str(i), "kind": "well", "name": f"W-{i}"} for i in range(n)]}])
    out = store.edits.make("h", [{"do": "retire", "thing": store.resolve_one("h", f"a:{i}")} for i in range(n)])
    start = time.perf_counter()
    store.edits.undo("h", out["id"])
    assert time.perf_counter() - start < 4 and store.edits.retired("h") == [] and store.lookup("h", f"a:{n - 1}")
