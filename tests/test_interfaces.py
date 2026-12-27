"""Interfaces: what a thing reports and can be told to do, whatever its kind."""
import copy
import io

import pytest
from rich.console import Console
from starlette.testclient import TestClient

from lattice import config
from lattice.app import create_app
from lattice.console import entity_view, ontology_view
from lattice.ontology import validate
from lattice.store import Invalid, Store

HOME = {
    "kinds": {
        "device": {"class": "equipment"},
        "entity": {"class": "reading", "implements": {"lockable": {"where": {"domain": ["lock"]}},
                                                      "switchable": {"where": {"domain": ["light", "switch"]}}}},
    },
    "interfaces": {
        "lockable": {"label": "Can be locked", "signals": {"locked": {"values": {"locked": "Locked", "unlocked": "Unlocked"}}},
                     "verbs": {"lock": {"label": "Lock"}, "unlock": None}},
        "switchable": {"signals": {"power": None}, "verbs": {"turn_on": None, "turn_off": None}},
    },
    "relations": {"part_of": {}},
}
FIELD = {
    "kinds": {"well": {"class": "equipment", "implements": {"gas_lifted": {"signals": {
        "tubing_pressure": {"relation": "part_of", "where": {"attribute": ["tubing_p"]}}}}}},
        "pump": {"implements": ["runs"]}, "tag": {"class": "reading"}},
    "interfaces": {"gas_lifted": {"signals": {"tubing_pressure": {"unit": "psig"}}, "verbs": {"set_injection": None}}, "runs": None},
    "relations": {"part_of": {}},
}


def draw(what) -> str:
    buf = io.StringIO()
    Console(file=buf, width=160).print(what)
    return buf.getvalue()


def names(res: dict) -> set[str]:
    return {e["name"] for e in res["entities"]}


@pytest.fixture
def home(store: Store) -> Store:
    store.set_ontology("h", HOME)
    store.put_records("h", [
        {"key": "d", "kind": "device", "name": "Front door", "attributes": {"domain": "lock"}},
        *({"key": k, "kind": "entity", "name": k, "attributes": {"domain": k.split(".")[0]}}
          for k in ("lock.front", "light.porch", "switch.pump", "sensor.freezer")),
        {"key": "odd", "kind": "entity", "name": "odd", "attributes": {"domain": ["lock"]}},
        {"key": "bare", "kind": "entity", "name": "bare"}], source="ha", replace=True)
    return store


@pytest.fixture
def field(store: Store) -> Store:
    store.set_ontology("f", FIELD)
    store.put_records("f", [{"key": k, "kind": "well", "name": k} for k in ("GL-01", "GL-02", "GL-03")] + [{"key": "P-1", "kind": "pump", "name": "P-1"}] +
                      [{"key": t, "kind": "tag", "name": t, "attributes": {"attribute": a}} for t, a in
                       (("PT-1", "tubing_p"), ("CP-1", "casing_p"), ("CP-2", "casing_p"), ("PT-3", "tubing_p"))], source="r", replace=True)
    store.put_relations("f", [{"type": "part_of", "from": f"r:{t}", "to": f"r:{w}", **more} for t, w, more in
                              (("PT-1", "GL-01", {}), ("CP-1", "GL-01", {}), ("CP-2", "GL-02", {}), ("PT-3", "GL-03", {"valid_to": "2020-01-01"}))],
                        source="r", replace=True)
    return store


def test_a_kind_has_an_interface_for_the_things_its_terms_fit(home):
    has = {e["name"]: e["interfaces"] for e in home.entities("h")["entities"]}
    assert has == {"Front door": [], "lock.front": ["lockable"], "light.porch": ["switchable"], "switch.pump": ["switchable"],
                   "sensor.freezer": [], "odd": [], "bare": []}


def test_things_are_listed_by_interface_whatever_their_kind(home, field):
    assert names(home.entities("h", interface="switchable")) == {"light.porch", "switch.pump"}
    assert home.entities("h", interface="lockable")["total"] == 1
    assert names(home.entities("h", interface="switchable", q="porch")) == {"light.porch"}
    assert names(field.entities("f", interface="runs")) == {"P-1"}
    with pytest.raises(Invalid, match="there are: lockable, switchable"):
        home.entities("h", interface="lokable")


def test_a_value_set_by_hand_counts(home):
    bare = home.entities("h", q="bare")["entities"][0]["id"]
    home.set_overrides("h", bare, {"domain": "lock"})
    assert names(home.entities("h", interface="lockable")) == {"lock.front", "bare"}


def test_a_signal_is_the_things_own_or_a_related_ones(home, field):
    lock = home.entities("h", interface="lockable")["entities"][0]
    assert home.entity("h", lock["id"])["signals"] == {"lockable": {"locked": [{"id": lock["id"], "kind": "entity", "name": "lock.front"}]}}
    wells = {e["name"]: field.entity("f", e["id"])["signals"]["gas_lifted"]["tubing_pressure"] for e in field.entities("f", kind="well")["entities"]}
    assert {w: [s["name"] for s in by] for w, by in wells.items()} == {"GL-01": ["PT-1"], "GL-02": [], "GL-03": []}  # GL-03's ended


def test_the_list_says_who_has_each_and_what_is_missing(home, field):
    got = {i["name"]: i for i in field.interfaces("f")}
    lifted = got["gas_lifted"]
    assert lifted["entities"] == 3 and list(lifted["kinds"]) == ["well"] and lifted["signals"]["tubing_pressure"]["unit"] == "psig"
    assert [(m["signal"], m["name"]) for m in lifted["missing"]] == [("tubing_pressure", "GL-02"), ("tubing_pressure", "GL-03")]
    assert lifted["missing_total"] == 2 and len(field.interfaces("f", limit=1)[0]["missing"]) == 1
    assert got["runs"] == {"name": "runs", "label": "runs", "description": "", "signals": {}, "verbs": {}, "entities": 1,
                           "kinds": {"pump": {"where": {}, "signals": {}}}, "missing": [], "missing_total": 0}
    assert {i["name"]: (i["entities"], i["missing_total"]) for i in home.interfaces("h")} == {"lockable": (1, 0), "switchable": (2, 0)}


def test_an_interface_nothing_implements_yet(store):
    store.set_ontology("s", {"interfaces": {"lockable": {"verbs": {"lock": None}}}})
    assert store.interfaces("s")[0]["entities"] == 0
    assert store.entities("s", interface="lockable") == {"total": 0, "entities": []}


def test_mistakes_are_refused():
    assert validate(HOME) == [] and validate(FIELD) == []

    def wrong(doc: dict, change) -> str:
        doc = copy.deepcopy(doc)
        change(doc)
        return "; ".join(validate(doc))
    has = lambda d: d["kinds"]["entity"]["implements"]  # noqa: E731
    well = lambda d: d["kinds"]["well"]["implements"]["gas_lifted"]["signals"]  # noqa: E731
    assert "entity.implements.lokable: no such interface" in wrong(HOME, lambda d: has(d).update(lokable=None))
    assert "lockable: unknown key when" in wrong(HOME, lambda d: has(d)["lockable"].update(when={}))
    assert "lockable.where.domain: the values that count" in wrong(HOME, lambda d: has(d)["lockable"].update(where={"domain": "lock"}))
    assert "lockable: unknown key actions" in wrong(HOME, lambda d: d["interfaces"]["lockable"].update(actions={}))
    assert "quote on, off" in wrong(HOME, lambda d: d["interfaces"]["switchable"]["signals"].update(power={"values": {True: "On"}}))
    assert "quote on, off" in wrong(HOME, lambda d: d["interfaces"]["switchable"]["verbs"].update({True: None}))
    assert "verbs: a mapping" in wrong(HOME, lambda d: d["interfaces"]["switchable"].update(verbs=["turn_on"]))
    assert "gas_lifted has no such signal" in wrong(FIELD, lambda d: well(d).update(casing={"relation": "part_of"}))
    assert "with relation" in wrong(FIELD, lambda d: well(d).update(tubing_pressure={"where": {}}))
    assert "a list of interfaces" in wrong(FIELD, lambda d: d["kinds"]["pump"].update(implements="runs"))
    assert "relation type in is not" in wrong({**FIELD, "strict": True}, lambda d: well(d)["tubing_pressure"].update(relation="in"))
    assert "interfaces.True: a name is text" in wrong(HOME, lambda d: d["interfaces"].update({True: {}}))
    assert "fit in 64 bits" in wrong(HOME, lambda d: has(d)["lockable"].update(where={"serial": [2 ** 63]}))
    assert "or a backslash" in wrong(HOME, lambda d: has(d)["lockable"].update(where={"a\\b": ["x"]}))
    assert "interfaces: a mapping" in wrong(HOME, lambda d: d.update(interfaces=["lockable"]))


def test_over_http(home, tmp_path, monkeypatch):
    monkeypatch.delenv("LATTICE_TOKEN", raising=False)
    c = TestClient(create_app(config.Config(data_dir=str(tmp_path)), home))
    r = c.get("/api/ns/h/entities?interface=lockable").json()
    assert names(r) == {"lock.front"}
    assert [i["name"] for i in c.get("/api/ns/h/interfaces").json()["interfaces"]] == ["lockable", "switchable"]
    assert c.get("/api/ns/h/entities?interface=nope").status_code == 400
    assert c.get("/api/ns/nope/interfaces").status_code == 404


def test_the_consoles_say_it(home):
    text = draw(ontology_view(HOME, None, "h"))
    assert "Interfaces" in text and "entity whose domain is light or switch" in text
    odd = {"interfaces": {"x": None}, "kinds": {"k": {"implements": {"x": {"where": {"a": ["[/x]"]}}}}}}
    assert "k whose a is [/x]" in draw(ontology_view(odd))
    lock = home.entities("h", interface="lockable")["entities"][0]["id"]
    assert "has lockable" in draw(entity_view(home.entity("h", lock)))
