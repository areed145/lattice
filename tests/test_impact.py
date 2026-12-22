"""Impact: which way a failure travels along the ontology's relations, and the walk both ways."""
import pytest

from lattice.ontology import validate
from lattice.store import Invalid, NotFound, Store

HOUSE = {
    "relations": {"part_of": {}, "powered_by": {"impact": "upstream"}, "online_via": {"impact": "upstream"},
                  "feeds": {"impact": "downstream"}},
    "identifiers": {"n": {"match": "exact"}},
}


@pytest.fixture
def house(store: Store) -> Store:
    store.set_ontology("h", HOUSE)
    names = ["HOUSE", "PANEL", "UPS", "ROUTER", "FREEZER", "SUMP", "WELL", "TANK"]
    store.put_records("h", [{"key": n, "kind": "x", "name": n, "identifiers": {"n": n}} for n in names], source="r", replace=True)
    rels = [("powered_by", "UPS", "PANEL"), ("powered_by", "ROUTER", "UPS"), ("powered_by", "FREEZER", "PANEL"),
            ("powered_by", "WELL", "PANEL"), ("feeds", "WELL", "TANK"), ("online_via", "PANEL", "ROUTER"),
            ("part_of", "FREEZER", "HOUSE"), ("part_of", "PANEL", "HOUSE")]
    store.put_relations("h", [{"type": t, "from": f"r:{a}", "to": f"r:{b}"} for t, a, b in rels]
                        + [{"type": "powered_by", "from": "r:SUMP", "to": "r:PANEL", "valid_from": "2020-01-01",
                            "valid_to": "2021-01-01"}], source="r", replace=True)
    return store


def walk(s: Store, name: str, **kw) -> dict:
    return {e["name"]: (e["depth"], e["via"]) for e in s.impact("h", s.resolve_one("h", f"n={name}"), **kw)["entities"]}


def test_impact_is_checked():
    assert validate(HOUSE) == []
    assert any("relations.x.impact" in e for e in validate({"relations": {"x": {"impact": "sideways"}}}))


def test_downstream_mixes_types_and_directions(house):
    # the well is powered_by the panel (against the arrow), and feeds the tank (along it); the cycle through the
    # router ends; part_of carries nothing; the sump's relation ended
    assert walk(house, "PANEL") == {"FREEZER": (1, "powered_by"), "UPS": (1, "powered_by"), "WELL": (1, "powered_by"),
                                    "ROUTER": (2, "powered_by"), "TANK": (2, "feeds")}
    assert walk(house, "PANEL", depth=1).keys() == {"FREEZER", "UPS", "WELL"}
    assert "SUMP" in walk(house, "PANEL", at="2020-06-01")


def test_upstream_is_the_reverse(house):
    assert walk(house, "TANK", direction="upstream", depth=2) == {"WELL": (1, "feeds"), "PANEL": (2, "powered_by")}
    assert walk(house, "HOUSE", direction="upstream") == {}


def test_bad_asks(house):
    with pytest.raises(NotFound):
        house.impact("h", "lt-nope")
    with pytest.raises(Invalid):
        house.impact("h", house.resolve_one("h", "n=PANEL"), direction="sideways")
    assert house.impact("h", house.resolve_one("h", "n=PANEL"), limit=2)["truncated"] is True


def test_route(loaded):
    from lattice import client
    lt = client.Lattice("http://testserver", "crm")
    eid = lt.lookup("crm:P-1")
    got = lt.impact(eid[0] if isinstance(eid, list) else eid)
    assert got["entities"] == [] and got["direction"] == "downstream"  # the crm ontology marks no impact
    with pytest.raises(client.LatticeError) as e:
        lt.impact(got["root"], direction="sideways")
    assert e.value.status == 400
