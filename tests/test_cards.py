"""The cards about one thing (areed145/relay#32): where it is, what is in it, its connections and its details."""
import pytest
from lattice.app import create_app
from starlette.testclient import TestClient

from lattice import config

ONTO = {
    "kinds": {"station": {"label": "Station"}, "unit": {"label": "Compressor unit"},
              "tag": {"label": "Reading", "class": "reading"}},
    "identifiers": {"tag_no": {"match": "exact"}},
    "relations": {"part_of": {"label": "Part of"}, "feeds": {"label": "Feeds"}},
    "hierarchies": {"equipment": {"label": "Equipment", "relations": ["part_of"]}},
    "source_priority": ["sap", "maximo"],
}
SOURCES = [
    {"source": "sap", "records": [
        {"key": "S", "kind": "station", "name": "North"}, {"key": "P", "kind": "station", "name": "Plant"},
        {"key": "K1", "kind": "unit", "name": "K-1", "identifiers": {"tag_no": "K-1"},
         "attributes": {"serial_number": "77", "year": 2019, "spare": True, "nothing": None,
                        "rated": {"power": 400, "unit": "hp"}}},
        {"key": "K2", "kind": "unit", "name": "K-2"}, {"key": "T", "kind": "tag", "name": "A temperature"}],
     "relations": [{"type": "part_of", "from": "sap:S", "to": "sap:P"}, {"type": "part_of", "from": "sap:K1", "to": "sap:S"},
                   {"type": "part_of", "from": "sap:K2", "to": "sap:S"}, {"type": "part_of", "from": "sap:T", "to": "sap:S"},
                   {"type": "feeds", "from": "sap:K1", "to": "sap:K2"},
                   {"type": "feeds", "from": "sap:K1", "to": "sap:P", "valid_to": "2020-01-01"}]},
    {"source": "maximo", "records": [{"key": "9", "kind": "unit", "identifiers": {"tag_no": "K-1"},
                                       "attributes": {"serial_number": "78"}}]},
]


@pytest.fixture
def cfg(tmp_path):
    return config.Config(data_dir=str(tmp_path), console=config.Config().console)


@pytest.fixture
def web(cfg):
    cfg.console.on = False
    c = TestClient(create_app(cfg))
    c.put("/api/ns/other", json={"ontology": {}})
    c.put("/api/ns/plant", json={"ontology": ONTO})
    assert c.post("/api/ns/plant/sync", json={"sources": SOURCES}).status_code == 200
    return c


def cards(web, ref, **kw):
    eid = web.get("/api/ns/plant/lookup", params={"ref": ref}).json()["entities"][0]
    return {c["id"]: c for c in web.get("/api/cards", params={"entity": eid}, **kw).json()["cards"]}


def said(card):
    return [(r.get("label"), r["text"], r.get("note")) for r in card["rows"]]


def test_a_unit_says_where_it_is_what_it_feeds_and_where_each_value_is_from(web):
    got = cards(web, "sap:K1")
    assert list(got) == ["where", "connected", "details"], "nothing is in it, so there is no card for that"
    assert said(got["where"]) == [("Equipment", "North", "in Plant")]
    assert got["where"]["rows"][0]["to"]["kind"] == "entity"
    assert said(got["connected"]) == [("Feeds", "K-2", "Compressor unit")], "what has ended isn't connected now"
    details = said(got["details"])
    assert details[0] == ("Kind", "Compressor unit", None)
    assert ("Serial number", "77", "sap; maximo says 78") in details
    assert {("Year", "2019", "sap"), ("Spare", "yes", "sap"), ("Rated", "Power: 400, Unit: hp", "sap")} <= set(details)
    assert not any(label == "Nothing" for label, *_ in details)
    assert details[-2:] == [("In sap", "K1", None), ("In maximo", "9", None)]
    assert [r["label"] for r in got["details"]["rows"] if r.get("tone")] == ["Serial number"]


def test_the_other_end_says_it_the_other_way_round(web):
    assert said(cards(web, "sap:K2")["connected"]) == [("Feeds this", "K-1", "Compressor unit")]


def test_a_station_lists_its_units_before_its_readings(web):
    inside = cards(web, "sap:S")["inside"]
    assert [r["text"] for r in inside["rows"]] == ["K-1", "K-2", "A temperature"]
    assert (inside["rank"], inside["total"]) == ("know", 3)


def test_a_value_set_by_hand_says_by_whom(web):
    eid = web.get("/api/ns/plant/lookup", params={"ref": "sap:K1"}).json()["entities"][0]
    web.put(f"/api/ns/plant/entities/{eid}/overrides", json={"fields": {"serial_number": "79"}, "by": "adam"})
    row = next(r for r in cards(web, "sap:K1")["details"]["rows"] if r.get("label") == "Serial number")
    assert row["text"] == "79" and row["note"].startswith("set by adam")


def test_a_thing_it_doesnt_have_has_no_cards_and_none_named_is_wrong(web):
    assert web.get("/api/cards", params={"entity": "lt-0000000000"}).json() == {"cards": []}
    assert web.get("/api/cards").status_code == 400


def test_a_caller_sees_only_what_it_may_read(web, cfg, monkeypatch):
    assert cards(web, "sap:K1")
    eid = web.get("/api/ns/plant/lookup", params={"ref": "sap:K1"}).json()["entities"][0]
    cfg.clients = [config.Client("other", "OTHER", ["other"], "read"), config.Client("plant", "PLANT", ["plant"], "read")]
    monkeypatch.setenv("OTHER", "o")
    monkeypatch.setenv("PLANT", "p")

    def ask(token):
        return web.get("/api/cards", params={"entity": eid}, headers={"Authorization": f"Bearer {token}"})
    assert len(ask("p").json()["cards"]) == 3
    assert ask("o").json() == {"cards": []}
    assert ask("wrong").status_code == 401


def test_what_a_hierarchy_has_under_a_thing_isnt_in_it_when_that_says_so(web):
    flow = {"label": "Flow", "relations": ["feeds"], "contains": False}
    onto = ONTO | {"hierarchies": ONTO["hierarchies"] | {"flow": flow}}
    assert web.put("/api/ns/plant", json={"ontology": onto}).status_code == 200
    fed, feeds = cards(web, "sap:K2"), cards(web, "sap:K1")
    assert "inside" not in fed and said(fed["connected"]) == [("Feeds this", "K-1", "Compressor unit")]
    assert said(feeds["where"]) == [("Equipment", "North", "in Plant")] and said(feeds["connected"]) == [("Feeds", "K-2", "Compressor unit")]


def test_what_is_in_the_same_folder_goes_by_its_short_name_and_a_shape_is_no_detail(web):
    here = {"type": "Point", "coordinates": [-96.5, 28.4]}
    records = [{"key": "W", "kind": "unit", "name": "field/W-1", "attributes": {"geometry": here, "latitude": 28.4, "depth": 9}},
               {"key": "PAD", "kind": "station", "name": "field/PAD-1"}, {"key": "N", "kind": "station", "name": "field/NORTH"},
               {"key": "O", "kind": "unit", "name": "other/W-1"}]
    relations = [{"type": "part_of", "from": "gis:W", "to": "gis:PAD"}, {"type": "part_of", "from": "gis:PAD", "to": "gis:N"},
                 {"type": "feeds", "from": "gis:W", "to": "gis:O"}]
    assert web.post("/api/ns/plant/sync", json={"sources": [{"source": "gis", "records": records, "relations": relations}]}).is_success
    got = cards(web, "gis:W")
    assert said(got["where"]) == [("Equipment", "PAD-1", "in NORTH")]
    assert said(got["connected"]) == [("Feeds", "other/W-1", "Compressor unit")]
    assert [label for label, *_ in said(got["details"])] == ["Kind", "Depth", "In gis"]


def test_where_it_is_goes_by_the_physical_hierarchy_first(web):
    """Two hierarchies that say the same of a thing are one row, in the words of the physical one, wherever that is listed."""
    routes = {"label": "Routes", "relations": ["part_of"], "single_parent": False}
    assert web.put("/api/ns/plant", json={"ontology": ONTO | {"hierarchies": {"routes": routes} | ONTO["hierarchies"]}}).status_code == 200
    assert said(cards(web, "sap:K1")["where"]) == [("Equipment", "North", "in Plant")]
