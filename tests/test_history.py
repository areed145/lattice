"""What was where, and when: a swap keeps both the place's history and the equipment's."""
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from lattice.ontology import validate
from lattice.store import Invalid, Store

PACK = yaml.safe_load((Path(__file__).parent.parent / "examples" / "industrial" / "ontology.yaml").read_text())
NOW = datetime.now(UTC).date()
TODAY = NOW.isoformat()
WAS = (NOW - timedelta(days=30)).isoformat()


def rel(pump: str, place: str = "P-101", kind: str = "installed_at", **more) -> dict:
    return {"type": kind, "from": f"serial={pump}", "to": f"cmms:{place}", **more}


@pytest.fixture
def plant(store: Store) -> Store:
    store.set_ontology("p", PACK)
    place = [{"key": k, "kind": kind, "name": k, "identifiers": {"place": k}} for k, kind in
             (("Acme", "enterprise"), ("North", "site"), ("Crude", "area"), ("Charge", "unit"), ("Stores", "storage"))]
    store.put_records("p", [*place, *({"key": k, "kind": "position", "name": k, "identifiers": {"position": k},
                                       "attributes": {"equipment_class": "pump"}} for k in ("P-101", "P-102")),
                            *({"key": f"A{n}", "kind": "equipment", "name": f"Pump {n}", "identifiers": {"serial": f"SN{n}", "asset": f"A{n}"}}
                              for n in (1, 2)),
                            {"key": "XI-101", "kind": "tag", "name": "XI-101", "identifiers": {"tag": "XI-101"}, "attributes": {"measures": "running"}}],
                      source="cmms", replace=True)
    store.put_relations("p", [{"type": "part_of", "from": f"cmms:{a}", "to": f"cmms:{b}"} for a, b in
                              (("North", "Acme"), ("Crude", "North"), ("Charge", "Crude"), ("P-101", "Charge"), ("P-102", "Charge"), ("Stores", "North"))] +
                        [{"type": "measures", "from": "cmms:XI-101", "to": "cmms:P-101"}], source="drawings", replace=True)
    return store


def load(s: Store, *rels: dict) -> dict:
    return s.put_relations("p", list(rels), source="cmms", replace=True)


def at(s: Store, ref: str, when: str | None = None, kind: str = "installed_at") -> list[tuple]:
    """(the other end, from, to) of each of a thing's installations"""
    eid = s.lookup("p", ref)[0]
    return sorted(((r["from_name"] if r["to_entity"] == eid else r["to_name"], r["valid_from"], r["valid_to"])
                  for r in s.relations("p", entity=eid, rtype=kind, at=when)["relations"]), key=lambda x: (x[0], x[1] or ""))


def test_the_example_is_sound(plant):
    assert validate(PACK) == []
    assert plant.hierarchy_check("p", "location")["total"] == 0
    startable = plant.interfaces("p")[0]
    assert startable["entities"] == 2 and [m["name"] for m in startable["missing"]] == ["P-102"]


def test_a_swap_from_a_source_that_sends_only_what_is_so_now(plant):
    load(plant, rel("SN1"), rel("SN2", "Stores", "stored_at"))
    assert at(plant, "position=P-101") == [("Pump 1", None, None)]  # nobody said since when
    got = load(plant, rel("SN2"), rel("SN1", "Stores", "stored_at"))
    assert got == {"added": 2, "updated": 0, "unchanged": 0, "removed": 0, "ended": 2, "written": 2}
    # the place: pump 1 until today, pump 2 since
    assert at(plant, "position=P-101") == [("Pump 1", None, TODAY), ("Pump 2", TODAY, None)]
    assert at(plant, "position=P-101", WAS) == [("Pump 1", None, TODAY)]
    assert at(plant, "position=P-101", f"{TODAY}T23:59") == [("Pump 2", TODAY, None)]
    # the pumps: each has its own
    assert at(plant, "serial=SN1") == [("P-101", None, TODAY)] and at(plant, "serial=SN2") == [("P-101", TODAY, None)]
    # the position is the same thing, with its reading, and nothing of the pump's
    position = plant.entity("p", plant.lookup("p", "position=P-101")[0])
    assert position["signals"]["startable"]["running"][0]["name"] == "XI-101" and "serial" not in str(position["attributes"])
    # the same load again changes nothing, and neither does another
    for _ in range(2):
        assert load(plant, rel("SN2"), rel("SN1", "Stores", "stored_at")) == {"added": 0, "updated": 0, "unchanged": 2, "removed": 0, "written": 2}


def test_a_pump_that_comes_back_has_two_periods(plant):
    load(plant, rel("SN1", valid_from="2025-01-01"))
    load(plant, rel("SN2", valid_from="2025-06-01"))
    assert load(plant, rel("SN1", valid_from="2025-09-01"))["ended"] == 1
    assert at(plant, "position=P-101") == [("Pump 1", "2025-01-01", "2025-06-01"), ("Pump 1", "2025-09-01", None), ("Pump 2", "2025-06-01", "2025-09-01")]
    assert at(plant, "position=P-101", "2025-07-01") == [("Pump 2", "2025-06-01", "2025-09-01")]


def test_a_source_that_says_the_end_itself(plant):
    load(plant, rel("SN1", valid_from="2025-01-01"))
    ended = rel("SN1", valid_from="2025-01-01", valid_to="2025-06-01")
    assert load(plant, ended, rel("SN2", valid_from="2025-06-01"))["updated"] == 1
    want = [("Pump 1", "2025-01-01", "2025-06-01"), ("Pump 2", "2025-06-01", None)]
    assert at(plant, "position=P-101") == want
    assert "ended" not in load(plant, rel("SN2", valid_from="2025-06-01"))  # it stops sending the old one, which stays
    assert at(plant, "position=P-101") == want
    assert load(plant, rel("SN1", valid_from="2025-08-01"))["added"] == 1   # under the key the first period had
    assert at(plant, "serial=SN1") == [("P-101", "2025-01-01", "2025-06-01"), ("P-101", "2025-08-01", None)]


def test_a_wrong_date_is_put_right_and_a_mistake_of_today_goes(plant):
    load(plant, rel("SN1", valid_from="2025-01-01"))
    assert load(plant, rel("SN1", valid_from="2025-02-01"))["updated"] == 1
    assert at(plant, "serial=SN1") == [("P-101", "2025-02-01", None)]
    load(plant, rel("SN1", valid_from="2025-02-01"), rel("SN2", "P-102", valid_from=TODAY))
    assert load(plant, rel("SN1", valid_from="2025-02-01"))["removed"] == 1
    assert at(plant, "serial=SN2") == []


def test_a_persons_correction_stays_with_the_period_it_was_about(plant):
    load(plant, rel("SN1"))
    one = plant.relations("p", rtype="installed_at")["relations"][0]["id"]
    plant.edits.make("p", [{"do": "correct", "relation": one, "valid_from": "2024-03-01"}], by="kim")
    load(plant, rel("SN2"))
    assert at(plant, "position=P-101") == [("Pump 1", "2024-03-01", TODAY), ("Pump 2", TODAY, None)]
    assert "ended" not in load(plant, rel("SN2"))
    load(plant, rel("SN1"))                                         # it's back, and that period is its own
    assert at(plant, "serial=SN1") == [("P-101", "2024-03-01", TODAY), ("P-101", TODAY, None)]
    plant.edits.undo("p", plant.edits.listed("p")["edits"][0]["id"], by="kim")
    assert at(plant, "serial=SN1") == [("P-101", None, TODAY), ("P-101", TODAY, None)]


def test_a_key_that_names_the_place(plant):
    load(plant, rel("SN1", key="slot", valid_from="2025-01-01"))
    assert load(plant, rel("SN2", key="slot", valid_from="2025-06-01")) == {"added": 1, "updated": 0, "unchanged": 0, "removed": 0, "ended": 1, "written": 1}
    assert at(plant, "position=P-101") == [("Pump 1", "2025-01-01", "2025-06-01"), ("Pump 2", "2025-06-01", None)]
    plant.put_relations("p", [rel("SN1", key="slot", valid_from="2025-09-01")], source="cmms")  # in part of a load too
    assert [x[2] for x in at(plant, "serial=SN2")] == ["2025-09-01"]


def test_two_past_periods_under_one_key(plant):
    load(plant, rel("SN1", valid_from="2024-01-01", valid_to="2024-02-01"))
    load(plant, rel("SN1", valid_from="2024-05-01", valid_to="2024-06-01"))
    assert at(plant, "serial=SN1") == [("P-101", "2024-01-01", "2024-02-01"), ("P-101", "2024-05-01", "2024-06-01")]
    assert load(plant, rel("SN1", valid_from="2024-05-02", valid_to="2024-06-01"))["updated"] == 1   # a date put right


def test_dates_as_registers_write_them(plant):
    load(plant, rel("SN1", valid_from="31/12/2020"))                # can't be read: the history stays all the same
    assert load(plant, rel("SN2", valid_from="2025"))["ended"] == 1
    assert at(plant, "position=P-101") == [("Pump 1", "31/12/2020", "2025-01-01"), ("Pump 2", "2025", None)]
    assert load(plant, rel("SN1", valid_from=2026))["ended"] == 1    # a year as a number, and one that isn't over
    want = [("Pump 1", "2026", None), ("Pump 1", "31/12/2020", "2025-01-01"), ("Pump 2", "2025", "2026-01-01")]
    assert at(plant, "position=P-101") == want
    assert load(plant, rel("SN1", valid_from="2026"))["unchanged"] == 1 and at(plant, "position=P-101") == want
    with pytest.raises(Invalid, match="valid_from: a date as text"):
        load(plant, rel("SN1", valid_from=20.5))


def test_a_load_that_missed_one_and_a_renamed_record_leave_one_period(plant):
    one = rel("SN1", valid_from="2025-01-01")
    load(plant, one)
    load(plant)
    assert load(plant, one)["updated"] == 1 and at(plant, "serial=SN1") == [("P-101", "2025-01-01", None)]
    load(plant)
    load(plant, {**one, "valid_to": "2025-03-01"})                  # its source says the end itself, later
    assert at(plant, "serial=SN1") == [("P-101", "2025-01-01", "2025-03-01")]
    load(plant, rel("SN2"))
    plant.put_records("p", [{"key": "P-101A", "previous_keys": ["P-101"], "kind": "position", "name": "P-101", "identifiers": {"position": "P-101"}}], source="cmms")
    assert "ended" not in load(plant, rel("SN2", "P-101A")) and len(at(plant, "serial=SN2")) == 1


def test_what_a_person_took_away_isnt_history(plant):
    load(plant, rel("SN1"))
    one = plant.relations("p", rtype="installed_at")["relations"][0]["id"]
    plant.edits.make("p", [{"do": "unrelate", "relation": one}], by="kim")
    load(plant, rel("SN2"))
    assert [x[0] for x in at(plant, "position=P-101")] == ["Pump 2"]


def test_a_dry_run_says_what_would_end(plant):
    load(plant, rel("SN1"))
    got = plant.sync("p", [{"source": "cmms", "relations": [rel("SN2")]}], dry_run=True)
    assert got["sources"]["cmms"]["relations"] == {"added": 1, "updated": 0, "unchanged": 0, "removed": 0, "ended": 1}
    assert at(plant, "position=P-101") == [("Pump 1", None, None)]


def test_a_batch_that_isnt_the_whole_ends_nothing_and_other_types_are_deleted(plant):
    load(plant, rel("SN1"))
    plant.put_relations("p", [rel("SN2", "P-102")], source="cmms")
    assert at(plant, "serial=SN2") == [("P-102", None, None)] and at(plant, "serial=SN1") == [("P-101", None, None)]
    assert plant.put_relations("p", [], source="drawings", replace=True)["removed"] == 7


def test_history_is_true_or_false():
    assert validate({"relations": {"installed_at": {"history": True}}}) == []
    assert "relations.installed_at.history" in validate({"relations": {"installed_at": {"history": "yes"}}})[0]
