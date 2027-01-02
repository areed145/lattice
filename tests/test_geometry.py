"""Things with a place on the Earth: GeoJSON shapes, with what is inside what and what depends on what."""
import json

import pytest
from starlette.testclient import TestClient

from lattice import config
from lattice.app import create_app
from lattice.geometry import geometry, site_map
from lattice.store import Store

ONTO = {
    "relations": {"part_of": {}, "powered_by": {"impact": "upstream"}, "flows_to": {"impact": "downstream"}},
    "hierarchies": {"where": {"relations": ["part_of"]}},
}
RING = [[-103, 31], [-102.9, 31], [-102.9, 31.1], [-103, 31.1], [-103, 31]]


def point(lon: float, lat: float) -> dict:
    return {"type": "Point", "coordinates": [lon, lat]}


def thing(key: str, **attributes) -> dict:
    return {"key": key, "kind": "thing", "name": key, "identifiers": {"tag": key}, "attributes": attributes}


@pytest.fixture
def yard(store: Store) -> Store:
    store.set_ontology("y", ONTO)
    store.put_records("y", [thing("shed", geometry={"type": "Polygon", "coordinates": [RING]}), thing("pump", geometry=json.dumps(point(-102.95, 31.05))),
                            thing("panel", latitude="31.2", longitude=-102.8), thing("tank", geometry=point(-102.7, 31)),
                            thing("gauge"), thing("lost"), thing("site")], source="s")
    store.put_relations("y", [{"type": t, "from": f"s:{a}", "to": f"s:{b}"} for t, a, b in (
        ("part_of", "pump", "shed"), ("part_of", "gauge", "pump"), ("part_of", "shed", "site"), ("part_of", "lost", "site"),
        ("powered_by", "gauge", "panel"), ("flows_to", "pump", "tank"), ("powered_by", "lost", "panel"), ("powered_by", "gauge", "pump"))], source="s")
    return store


def ids(s: Store) -> dict[str, str]:
    return {e["name"]: e["id"] for e in s.entities("y")["entities"]}


@pytest.mark.parametrize("shape", [
    point(-103, 31), {"type": "MultiPoint", "coordinates": [[1, 2]]}, {"type": "LineString", "coordinates": [[1, 2], [3, 4]]},
    {"type": "MultiLineString", "coordinates": [[[1, 2], [3, 4]]]}, {"type": "Polygon", "coordinates": [RING]},
    {"type": "MultiPolygon", "coordinates": [[RING], [RING]]}])
def test_a_shape_is_an_object_or_its_text(shape: dict):
    assert geometry(shape) == geometry(json.dumps(shape)) == shape


def test_a_height_is_left_out():
    assert geometry({"type": "Point", "coordinates": [1, 2, 300], "crs": "x"}) == point(1, 2)


@pytest.mark.parametrize(("wrong", "why"), [
    ("POINT (1 2)", "not JSON"), (None, "type is one of"), ({"type": "GeometryCollection", "geometries": []}, "type is one of"),
    (point(1432000.5, 6890000), "convert it to WGS 84 first"), (point(31, -103), "convert"), (point(float("nan"), 1), "finite"),
    ({"type": "Point"}, "a longitude and a latitude"), ({"type": "Point", "coordinates": [1]}, "a longitude and a latitude"),
    ({"type": "LineString", "coordinates": [[1, 2]]}, "a line needs 2"), ({"type": "LineString", "coordinates": []}, "not nested"),
    ({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]}, "ends where it began"),
    ({"type": "Polygon", "coordinates": RING}, "not nested|a longitude"), ({"type": "MultiPoint", "coordinates": [[1, 2]] * 10001}, "simplify")])
def test_what_is_wrong_with_a_shape_is_said(wrong, why: str):
    with pytest.raises(ValueError, match=why):
        geometry(wrong)


def test_a_map_has_its_things_and_what_depends_on_what(yard: Store):
    m, i = site_map(yard, "y"), ids(yard)
    assert m["type"] == "FeatureCollection" and m["bbox"] == [-103, 31, -102.7, 31.2]
    assert {f["properties"]["name"]: f["properties"]["in"] for f in m["features"]} == {"shed": None, "pump": i["shed"], "panel": None, "tank": None}
    assert next(f for f in m["features"] if f["id"] == i["panel"])["geometry"] == point(-102.8, 31.2)
    # the gauge has no place of its own, so what reaches it reaches the pump it is on, and what has none at all is left out
    assert sorted(m["links"]) == sorted([[i["panel"], i["pump"]], [i["pump"], i["tank"]]])


def test_a_thing_without_a_place_is_where_the_nearest_above_it_is(yard: Store):
    i = ids(yard)
    assert site_map(yard, "y", [i["gauge"], i["pump"], i["lost"], "nothing"])["of"] == {
        i["gauge"]: i["pump"], i["pump"]: i["pump"], i["lost"]: None, "nothing": None}


def test_a_thing_is_in_what_it_is_part_of_and_not_in_its_gate(yard: Store):
    """A hierarchy of what is behind which gate put every pad in its gate, so a map drew only the gate."""
    yard.set_ontology("y", {**ONTO, "relations": {**ONTO["relations"], "behind": {}},
                            "hierarchies": {"access": {"relations": ["behind", "part_of"], "single_parent": False},
                                            "flow": {"relations": ["flows_to"], "contains": False}, **ONTO["hierarchies"]}})
    yard.put_relations("y", [{"type": "behind", "from": f"s:{a}", "to": "s:panel"} for a in ("shed", "pump", "tank", "lost")], source="gates")
    m, i = site_map(yard, "y", [ids(yard)["gauge"], ids(yard)["lost"]]), ids(yard)
    assert {f["properties"]["name"]: f["properties"]["in"] for f in m["features"]} == {"shed": None, "pump": i["shed"], "panel": None, "tank": None}
    assert m["of"] == {i["gauge"]: i["pump"], i["lost"]: i["panel"]}, "what is part of nothing with a place is at its gate"


def test_a_place_that_cannot_be_read_is_listed(yard: Store):
    yard.put_records("y", [thing("pump", geometry="12 3"), thing("panel", latitude=31)], source="s")
    m = site_map(yard, "y")
    assert {f["properties"]["name"] for f in m["features"]} == {"shed", "tank"}
    assert {p["name"]: p["why"] for p in m["problems"]} == {"pump": "it is not JSON", "panel": "each position is a longitude and a latitude"}


def test_where_nothing_has_a_place_the_map_is_empty(store: Store):
    store.put_records("plain", [thing("pump")], source="s")
    assert site_map(store, "plain") == {"type": "FeatureCollection", "features": [], "links": [], "of": {}, "problems": []}


def test_the_api_serves_the_map(yard: Store, tmp_path):
    c = TestClient(create_app(config.Config(data_dir=str(tmp_path)), yard))
    i = ids(yard)
    got = c.get(f"/api/ns/y/map?of={i['gauge']},{i['tank']}").json()
    assert len(got["features"]) == 4 and got["of"] == {i["gauge"]: i["pump"], i["tank"]: i["tank"]}
    assert c.get("/api/ns/none/map").status_code == 404
    assert c.get("/api/ns/y/map", params={"of": ",".join("x" * 1001)}).status_code == 400


def test_a_detail_with_its_unit_counts_by_its_value(store: Store):
    """a detail can be {value, unit}, which is how a site's register gives it"""
    store.set_ontology("s", {"interfaces": {"carries": {}}, "kinds": {"thing": {
        "sorts": [{"label": "Water line", "where": {"service": ["water"]}}, {"label": "Wide line", "where": {"size": [8]}}],
        "implements": {"carries": {"where": {"service": ["water"]}}}}}})
    store.put_records("s", [thing("a", geometry=point(1, 1), service={"value": "water"}), thing("b", geometry=point(1, 1), size={"value": 8, "unit": "in"}),
                            thing("c", geometry=point(1, 1), service={"value": ["water"]}), thing("d", geometry=point(1, 1), service={"was": "water"})], source="s")
    assert {p["name"]: p["label"] for p in (f["properties"] for f in site_map(store, "s")["features"])} == {
        "a": "Water line", "b": "Wide line", "c": "thing", "d": "thing"}
    got = store.entities("s", interface="carries")["entities"]
    assert [e["name"] for e in got] == ["a"] and store.entity("s", got[0]["id"])["interfaces"] == ["carries"]


def test_things_of_one_kind_are_told_apart_by_what_they_carry(store: Store):
    sorts = [{"label": "Water line", "color": "#00f", "where": {"service": ["water"]}}, {"label": "Old line", "where": {"age": [9]}}]
    store.set_ontology("s", {"kinds": {"thing": {"label": "Line", "color": "#888", "sorts": sorts}}})
    store.put_records("s", [thing("a", geometry=point(1, 1), service="water"), thing("b", geometry=point(1, 1), service=["water"]),
                            thing("c", geometry=point(1, 1), age=9)], source="s")
    got = {p["name"]: (p["label"], p["color"]) for p in (f["properties"] for f in site_map(store, "s")["features"])}
    assert got == {"a": ("Water line", "#00f"), "b": ("Line", "#888"), "c": ("Old line", "#888")}
    for bad, why in (({}, "a list"), ([{"where": {"a": [1]}}], "label"), ([{"label": "x"}], "where"), ([{"label": "x", "color": 5, "where": {"a": [1]}}], "color"), ([{"label": "x", "where": {"a": 1}, "y": 1}], "unknown key y")):
        with pytest.raises(ValueError, match=why):
            store.set_ontology("s", {"kinds": {"thing": {"sorts": bad}}})
