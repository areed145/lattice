"""Classes: what sort of thing a kind is, in words every namespace shares."""
import pytest

from lattice.ontology import validate
from lattice.store import Invalid, Store

SITE = {
    "kinds": {"room": {"label": "Room", "class": "place"}, "well": {"class": "equipment"}, "pump": {"class": "equipment"},
              "person": {"label": "Person"}, "bare": None},
    "relations": {"located_in": {}},
    "hierarchies": {"location": {"relations": ["located_in"]}},
}


@pytest.fixture
def site(store: Store) -> Store:
    store.set_ontology("s", SITE)
    store.put_records("s", [{"key": k, "kind": k, "name": k} for k in ("room", "well", "pump", "person", "bare", "undeclared")],
                      source="r", replace=True)
    store.put_relations("s", [{"type": "located_in", "from": "r:pump", "to": "r:room"}], source="r", replace=True)
    return store


def names(res: dict) -> set[str]:
    return {e["name"] for e in res["entities"]}


def test_a_class_is_one_of_four():
    assert validate(SITE) == []
    for wrong in ("equipmnt", "", ["place"], True):
        assert any("kinds.x.class" in e for e in validate({"kinds": {"x": {"class": wrong}}})), wrong


def test_entities_carry_it_and_are_listed_by_it(site):
    assert {e["name"]: e["class"] for e in site.entities("s")["entities"]} == {
        "room": "place", "well": "equipment", "pump": "equipment", "person": None, "bare": None, "undeclared": None}
    got = site.entities("s", cls="equipment")
    assert names(got) == {"well", "pump"} and got["total"] == 2
    assert names(site.entities("s", cls="equipment", kind="well")) == {"well"}
    assert site.entities("s", cls="reading") == {"total": 0, "entities": []}  # a class no kind here has
    with pytest.raises(Invalid):
        site.entities("s", cls="equipmnt")


def test_kind_info_has_it(site):
    room = site.entities("s", kind="room")["entities"][0]["id"]
    assert site.entity("s", room)["class"] == "place"
    assert site.neighbors("s", room)["kind_info"]["pump"]["class"] == "equipment"
    assert site.neighbors("s", room)["kind_info"]["person"]["class"] is None


def test_a_changed_class_shows_at_once(site):
    site.set_ontology("s", {**SITE, "kinds": {**SITE["kinds"], "well": {"class": "place"}}})
    assert names(site.entities("s", cls="place")) == {"room", "well"}


def test_route_and_client(loaded):
    from lattice import client
    lt = client.Lattice("http://testserver", "crm")
    assert lt.entities(cls="place") == {"total": 0, "entities": []}  # the crm ontology gives no kind a class
    with pytest.raises(client.LatticeError) as e:
        lt.entities(cls="equipmnt")
    assert e.value.status == 400
