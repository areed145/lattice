"""The resolution engine on its own: matching, decisions, stable ids, golden values, suggestions."""
from itertools import count

from lattice.engine import Record, golden, resolve, suggestions
from lattice.ontology import Ontology

ONTO = Ontology({
    "identifiers": {
        "serial": {"match": "exact", "normalize": ["trim", "upper"], "unique": True},
        "tag": {"match": "exact", "normalize": ["upper", "alnum"]},
        "name": {"match": "suggest", "normalize": ["lower", "alnum"]},
        "label": {"match": "similar", "normalize": ["lower", "collapse"], "threshold": 0.85},
        "ip": {"match": "lookup"},
    },
    "source_priority": ["sap", "maximo"],
})


def ids():
    n = count(1)
    return lambda: f"lt-{next(n):06d}"


def rec(src, key, seq, kind="", **kw):
    ids_ = [list(x) for x in kw.pop("ids", [])]
    return Record(src, key, kind=kind, identifiers=ids_, seq=seq, **kw)


def test_records_with_a_shared_exact_identifier_are_one_entity():
    rs = [rec("sap", "1", 1, "pump", ids=[("tag", "20-P-1001A")]), rec("maximo", "a", 2, "pump", ids=[("tag", "20P1001a")]),
          rec("jde", "x", 3, "pump", ids=[("tag", "20-P-1002")])]
    out = resolve(rs, ONTO, mint=ids())
    assert out["crosswalk"]["sap:1"] == out["crosswalk"]["maximo:a"] != out["crosswalk"]["jde:x"]
    assert len(out["entities"]) == 2 and [e["type"] for e in out["events"]] == ["mint", "mint"]


def test_kinds_must_agree_unless_one_is_missing_or_the_scheme_crosses_kinds():
    rs = [rec("a", "1", 1, "tag", ids=[("tag", "X1")]), rec("b", "2", 2, "equipment", ids=[("tag", "X1")]),
          rec("c", "3", 3, "", ids=[("tag", "X1")])]
    out = resolve(rs, ONTO, mint=ids())
    cw = out["crosswalk"]
    assert cw["a:1"] != cw["b:2"] and cw["c:3"] == cw["a:1"]
    across = Ontology({"identifiers": {"tag": {"across_kinds": True}}})
    cw = resolve(rs, across, mint=ids())["crosswalk"]
    assert cw["a:1"] == cw["b:2"] == cw["c:3"]


def test_lookup_and_suggest_schemes_never_merge():
    rs = [rec("a", "1", 1, ids=[("ip", "10.0.0.2"), ("name", "Router")]), rec("b", "2", 2, ids=[("ip", "10.0.0.2"), ("name", "router")])]
    out = resolve(rs, ONTO, mint=ids())
    assert len(out["entities"]) == 2


def test_a_unique_scheme_refuses_a_merge_and_says_why():
    rs = [rec("sap", "1", 1, ids=[("tag", "P1"), ("serial", "SN1")]), rec("maximo", "2", 2, ids=[("tag", "P1"), ("serial", "sn2")])]
    out = resolve(rs, ONTO, mint=ids())
    assert len(out["entities"]) == 2
    assert out["issues"][0]["type"] == "refused" and "serial" in out["issues"][0]["why"]


def test_decisions_join_and_keep_apart():
    rs = [rec("a", "1", 1, ids=[("tag", "P1")]), rec("b", "2", 2, ids=[("tag", "P1")]), rec("c", "3", 3)]
    out = resolve(rs, ONTO, decisions=[("a:1", "b:2", False), ("a:1", "c:3", True)], mint=ids())
    cw = out["crosswalk"]
    assert cw["a:1"] == cw["c:3"] != cw["b:2"]
    # "different" holds for the whole entity: b can't join through c either
    rs.append(rec("d", "4", 4, ids=[("tag", "P1")]))
    cw = resolve(rs, ONTO, decisions=[("c:3", "b:2", False), ("a:1", "c:3", True)], mint=ids())["crosswalk"]
    assert cw["b:2"] != cw["a:1"]


def test_ids_are_stable_and_merges_point_at_the_winner():
    mint = ids()
    rs = [rec("a", "1", 1, ids=[("tag", "P1")]), rec("b", "2", 2, ids=[("tag", "P2")]), rec("c", "3", 3, ids=[("tag", "P2")])]
    first = resolve(rs, ONTO, mint=mint)
    e1, e2 = first["crosswalk"]["a:1"], first["crosswalk"]["b:2"]
    history = {i: None for i in first["entities"]}
    again = resolve(rs, ONTO, previous=first["crosswalk"], history=history, mint=mint)
    assert again["crosswalk"] == first["crosswalk"] and again["events"] == []
    # a now shares P2: the bigger side (b, c) keeps its id, a's id merges into it
    rs[0] = rec("a", "1", 1, ids=[("tag", "P1"), ("tag", "P2")])
    merged = resolve(rs, ONTO, previous=first["crosswalk"], history=history, mint=mint)
    assert set(merged["crosswalk"].values()) == {e2}
    assert {"type": "merge", "id": e1, "into": e2} in merged["events"] and merged["merged"] == {e1: e2}


def test_a_split_keeps_the_id_on_the_bigger_side_and_mints_for_the_rest():
    mint = ids()
    rs = [rec("a", "1", 1), rec("b", "2", 2), rec("c", "3", 3)]
    first = resolve(rs, ONTO, decisions=[("a:1", "b:2", True), ("a:1", "c:3", True)], mint=mint)
    e = first["crosswalk"]["a:1"]
    out = resolve(rs, ONTO, decisions=[("a:1", "b:2", True)], previous=first["crosswalk"], history={e: None}, mint=mint)
    assert out["crosswalk"]["a:1"] == out["crosswalk"]["b:2"] == e != out["crosswalk"]["c:3"]
    assert any(ev["type"] == "split" and ev["from"] == [e] for ev in out["events"])


def test_an_entity_whose_records_are_gone_is_retired():
    mint = ids()
    first = resolve([rec("a", "1", 1), rec("b", "2", 2)], ONTO, mint=mint)
    out = resolve([rec("a", "1", 1)], ONTO, previous=first["crosswalk"], history={i: None for i in first["entities"]}, mint=mint)
    assert {"type": "retire", "id": first["crosswalk"]["b:2"]} in out["events"]


def test_golden_values_follow_overrides_then_priority_then_newest():
    rs = [rec("maximo", "1", 1, "pump", name="Export pump", attributes={"manufacturer": "Sulzer", "rating": 5}, observed_at="2026-01-02"),
          rec("jde", "2", 2, "pump", name="OIL EXPORT PUMP", attributes={"manufacturer": "SULZER PUMPS", "rating": 7}, observed_at="2026-03-01"),
          rec("sap", "3", 3, "", attributes={"manufacturer": "Sulzer Pumps Ltd"}, observed_at="2025-01-01")]
    g = golden(rs, ONTO)
    assert g["attributes"]["manufacturer"] == "Sulzer Pumps Ltd"       # sap first in source_priority
    assert g["name"] == "Export pump" and g["kind"] == "pump"           # maximo before jde
    assert set(g["conflicts"]) == {"name", "manufacturer", "rating"}
    assert golden(rs, ONTO, {"name": "P-1001A", "rating": 6})["attributes"]["rating"] == 6
    newest = Ontology({})
    assert golden(rs, newest)["attributes"]["rating"] == 7               # no priority: the newest observation


def test_suggestions_from_suggest_and_similar_schemes():
    rs = [rec("ha", "1", 1, "device", ids=[("name", "Living Room TV")]), rec("px", "2", 2, "device", ids=[("name", "living-room tv")]),
          rec("x", "3", 3, "device", ids=[("label", "front door camera")]), rec("y", "4", 4, "device", ids=[("label", "front door camra")]),
          rec("z", "5", 5, "sensor", ids=[("name", "living room tv")])]
    out = resolve(rs, ONTO, mint=ids())
    s = suggestions(rs, out["crosswalk"], ONTO, entities=out["entities"])
    pairs = {frozenset((x["a"], x["b"])) for x in s}
    cw = out["crosswalk"]
    assert frozenset((cw["ha:1"], cw["px:2"])) in pairs and frozenset((cw["x:3"], cw["y:4"])) in pairs
    assert frozenset((cw["ha:1"], cw["z:5"])) not in pairs                # a sensor isn't a device
    s2 = suggestions(rs, cw, ONTO, decisions=[("ha:1", "px:2", False)], entities=out["entities"])
    assert frozenset((cw["ha:1"], cw["px:2"])) not in {frozenset((x["a"], x["b"])) for x in s2}


def test_normalizers_and_patterns():
    o = Ontology({"identifiers": {"name": {"normalize": [["(:\\d{2,5})$", ""], "lower", "alnum"]}, "mac": {"normalize": ["lower", "alnum"]}}})
    assert o.normalize("name", "Front Yard Camera:21068") == o.normalize("name", "front yard camera")
    assert o.normalize("mac", "AA:BB:CC:00:11:22") == o.normalize("mac", "aa-bb-cc-00-11-22")


def test_bad_ontologies_say_what_is_wrong():
    from lattice.ontology import validate
    errs = validate({"kinds": [], "identifiers": {"x": {"match": "fuzzy", "normalize": ["shout"]}}, "colour": 1})
    assert any("unknown key colour" in e for e in errs) and any("kinds" in e for e in errs)
    assert any("match" in e for e in errs) and any("normalize" in e for e in errs)
