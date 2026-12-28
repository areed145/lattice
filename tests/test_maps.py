"""Things with a place on a map: read as text or points, with what is inside what and what depends on what."""
import pytest
from starlette.testclient import TestClient

from lattice import config
from lattice.app import create_app
from lattice.maps import maps, points
from lattice.ontology import validate
from lattice.store import Store

ONTO = {
    "maps": {"yard": {"label": "The yard", "unit": "m"}},
    "relations": {"part_of": {}, "powered_by": {"impact": "upstream"}, "flows_to": {"impact": "downstream"}},
    "hierarchies": {"where": {"relations": ["part_of"]}},
}
SQUARE = "0 0, 10 0, 10 10, 0 10, 0 0"


def thing(key: str, **attributes) -> dict:
    return {"key": key, "kind": "thing", "name": key, "identifiers": {"tag": key}, "attributes": attributes}


@pytest.fixture
def yard(store: Store) -> Store:
    store.set_ontology("y", ONTO)
    store.put_records("y", [thing("shed", at=SQUARE), thing("pump", at="2 3"), thing("panel", at=[40, 5]), thing("tank", at="30 30"),
                            thing("gauge"), thing("lost"), thing("site")], source="s")
    store.put_relations("y", [{"type": t, "from": f"s:{a}", "to": f"s:{b}"} for t, a, b in (
        ("part_of", "pump", "shed"), ("part_of", "gauge", "pump"), ("part_of", "shed", "site"), ("part_of", "lost", "site"),
        ("powered_by", "gauge", "panel"), ("flows_to", "pump", "tank"), ("powered_by", "lost", "panel"), ("powered_by", "gauge", "pump"))], source="s")
    return store


def ids(s: Store, ns: str = "y") -> dict[str, str]:
    return {e["name"]: e["id"] for e in s.entities(ns)["entities"]}


def test_a_place_is_a_point_a_line_or_an_outline():
    assert points("120 45.5") == points([120, 45.5]) == [[120, 45.5]]
    assert points("0 0, 80 0") == points([[0, 0], ["80", 0]]) == [[0, 0], [80, 0]]
    for wrong in ("", "1", "1 2 3", "a b", "nan 1", [], None, 7, {"x": 1}, "1 2,", [[1, 2]] * 501):
        with pytest.raises(ValueError):
            points(wrong)


def test_a_map_has_its_things_and_what_depends_on_what(yard: Store):
    [m] = maps(yard, "y")["maps"]
    i = ids(yard)
    assert (m["name"], m["label"], m["unit"]) == ("yard", "The yard", "m")
    assert {t["name"]: t["in"] for t in m["things"]} == {"shed": None, "pump": i["shed"], "panel": None, "tank": None}
    # the gauge has no place of its own, so what reaches it reaches the pump it is on, and what has none at all is left out
    assert sorted(m["links"]) == sorted([[i["panel"], i["pump"]], [i["pump"], i["tank"]]])


def test_a_thing_without_a_place_is_where_the_nearest_above_it_is(yard: Store):
    i = ids(yard)
    assert maps(yard, "y", [i["gauge"], i["pump"], i["lost"], "nothing"])["of"] == {
        i["gauge"]: i["pump"], i["pump"]: i["pump"], i["lost"]: None, "nothing": None}


def test_a_place_that_cannot_be_read_is_listed(yard: Store):
    yard.set_ontology("y", ONTO | {"maps": {"yard": {}, "roof": None}})
    yard.put_records("y", [thing("shed", at=SQUARE, map="yard"), thing("pump", at="2", map="yard"), thing("tank", at="1 1", map="cellar")], source="s")
    got = maps(yard, "y")
    assert [(m["name"], len(m["things"])) for m in got["maps"]] == [("yard", 1), ("roof", 0)]
    assert {p["name"]: p["why"] for p in got["problems"]} == {
        "pump": "each point is two numbers, not 2", "tank": "no map cellar", "panel": "say which map its place is on"}


def test_a_namespace_without_maps_has_none(store: Store):
    store.put_records("plain", [thing("pump", at="2 3")], source="s")
    assert maps(store, "plain") == {"maps": [], "of": {}, "problems": []}


def test_a_map_is_checked():
    assert validate({"maps": {"yard": {"label": "Yard", "unit": "m"}, "roof": None}}) == []
    assert validate({"maps": {"yard": {"lat": 1}}}) == ["maps.yard: unknown key lat"]
    assert validate({"maps": {"yard": {"unit": 1}}}) == ["maps.yard.unit: text"]
    assert validate({"maps": ["yard"]}) and validate({"maps": {"yard": "m"}})


def test_the_api_serves_maps(yard: Store, tmp_path):
    c = TestClient(create_app(config.Config(data_dir=str(tmp_path)), yard))
    i = ids(yard)
    got = c.get(f"/api/ns/y/maps?of={i['gauge']},{i['tank']}").json()
    assert [len(m["things"]) for m in got["maps"]] == [4] and got["of"] == {i["gauge"]: i["pump"], i["tank"]: i["tank"]}
    assert c.get("/api/ns/none/maps").status_code == 404
    assert c.get("/api/ns/y/maps", params={"of": ",".join("x" * 1001)}).status_code == 400
