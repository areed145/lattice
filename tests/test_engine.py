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
        "phone": {"match": "lookup", "normalize": ["digits"]},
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
    rs = [rec("a", "1", 1, ids=[("phone", "555 0100"), ("name", "Ana")]), rec("b", "2", 2, ids=[("phone", "555-0100"), ("name", "ana")])]
    out = resolve(rs, ONTO, mint=ids())
    assert len(out["entities"]) == 2


def test_a_record_with_several_values_of_a_unique_scheme_bridges_them():
    # a device with two NICs: the record that lists both macs proves they belong together
    onto = Ontology({"identifiers": {"mac": {"unique": True}}})
    rs = [rec("ha", "pi", 1, ids=[("mac", "aa"), ("mac", "bb")]), rec("unifi", "eth", 2, ids=[("mac", "aa")]),
          rec("unifi", "wlan", 3, ids=[("mac", "bb")]), rec("unifi", "other", 4, ids=[("mac", "cc")])]
    out = resolve(rs, onto, mint=ids())
    cw = out["crosswalk"]
    assert cw["ha:pi"] == cw["unifi:eth"] == cw["unifi:wlan"] != cw["unifi:other"] and not out["issues"]


def test_an_id_whose_records_are_all_gone_is_retired():
    first = resolve([rec("a", "1", 1), rec("a", "2", 2)], ONTO, mint=ids())
    gone = first["crosswalk"]["a:2"]
    out = resolve([rec("a", "1", 1)], ONTO, previous={"a:1": first["crosswalk"]["a:1"]},
                  history={i: None for i in first["entities"]}, live_ids=list(first["entities"]), mint=ids())
    assert {"type": "retire", "id": gone} in out["events"]


def test_a_refusal_a_decision_explains_is_marked():
    rs = [rec("a", "1", 1, ids=[("tag", "P1")]), rec("b", "2", 2, ids=[("tag", "P1")])]
    out = resolve(rs, ONTO, decisions=[("a:1", "b:2", False)], mint=ids())
    assert out["issues"][0]["decided"] is True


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
    rs = [rec("crm", "1", 1, "org", ids=[("name", "Northwind Traders")]), rec("erp", "2", 2, "org", ids=[("name", "northwind-traders")]),
          rec("x", "3", 3, "org", ids=[("label", "acme industrial supply")]), rec("y", "4", 4, "org", ids=[("label", "acme industrail supply")]),
          rec("z", "5", 5, "person", ids=[("name", "northwind traders")])]
    out = resolve(rs, ONTO, mint=ids())
    s = suggestions(rs, out["crosswalk"], ONTO, entities=out["entities"])
    pairs = {frozenset((x["a"], x["b"])) for x in s}
    cw = out["crosswalk"]
    assert frozenset((cw["crm:1"], cw["erp:2"])) in pairs and frozenset((cw["x:3"], cw["y:4"])) in pairs
    assert frozenset((cw["crm:1"], cw["z:5"])) not in pairs               # a person isn't an organization
    s2 = suggestions(rs, cw, ONTO, decisions=[("crm:1", "erp:2", False)], entities=out["entities"])
    assert frozenset((cw["crm:1"], cw["erp:2"])) not in {frozenset((x["a"], x["b"])) for x in s2}


def test_normalizers_and_patterns():
    o = Ontology({"identifiers": {"name": {"normalize": ["lower", [",? (inc|llc)\\.?$", ""], "alnum"]}, "phone": {"normalize": ["digits"]}}})
    assert o.normalize("name", "Northwind Traders, Inc.") == o.normalize("name", "northwind traders")
    assert o.normalize("phone", "+1 (555) 010-0100") == o.normalize("phone", "1-555-010-0100")


def test_bad_ontologies_say_what_is_wrong():
    from lattice.ontology import validate
    errs = validate({"kinds": [], "identifiers": {"x": {"match": "fuzzy", "normalize": ["shout"]}}, "colour": 1})
    assert any("unknown key colour" in e for e in errs) and any("kinds" in e for e in errs)
    assert any("match" in e for e in errs) and any("normalize" in e for e in errs)


def test_a_record_with_no_kind_does_not_bridge_two_kinds():
    rs = [rec("a", "1", 1, "pump", ids=[("tag", "X-1")]), rec("b", "1", 2, ids=[("tag", "X-1")]),
          rec("c", "1", 3, "motor", ids=[("tag", "X-1")])]
    out = resolve(rs, ONTO, mint=ids())
    groups = sorted(sorted(e["members"]) for e in out["entities"].values())
    assert groups == [["a:1", "b:1"], ["c:1"]]
    assert all(not e["conflicts"].get("kind") for e in out["entities"].values())
    (issue,) = out["issues"]
    assert issue["type"] == "refused" and issue["b"] == "c:1" and issue["why"] == "kinds differ: pump and motor"


def test_kinds_that_disagree_record_to_record_still_stay_apart_without_an_issue():
    rs = [rec("a", "1", 1, "pump", ids=[("tag", "X-1")]), rec("c", "1", 2, "motor", ids=[("tag", "X-1")])]
    out = resolve(rs, ONTO, mint=ids())
    assert len(out["entities"]) == 2 and out["issues"] == []


def test_similar_values_are_all_compared_however_many_there_are():
    import random
    import string
    rnd = random.Random(1)
    rs = [rec("s", str(i), i, ids=[("label", "a" + "".join(rnd.choices(string.digits, k=12)))]) for i in range(3200)]
    rs += [rec("s", "z1", 5001, ids=[("label", "zeta pump station north")]),
           rec("t", "z2", 5002, ids=[("label", "zeta pump station nort")])]
    out = resolve(rs, ONTO, mint=ids())
    z = {out["crosswalk"]["s:z1"], out["crosswalk"]["t:z2"]}
    assert any({s["a"], s["b"]} == z for s in suggestions(rs, out["crosswalk"], ONTO, limit=10 ** 6))


def test_similar_pairs_match_comparing_every_pair():
    import difflib
    import random

    from lattice.engine import similar_pairs
    rnd = random.Random(7)
    words = ["pump", "station", "north", "motor", "valve", "aa", "ab", "p-", "10", "1"]
    for _ in range(150):
        vals = set()
        while len(vals) < rnd.randint(2, 40):
            v = list(" ".join(rnd.choice(words) for _ in range(rnd.randint(1, 5))))
            for _ in range(rnd.randint(0, 3)):
                v[rnd.randrange(len(v))] = rnd.choice("abmnp 01")
            vals.add("".join(v))
        th = rnd.choice([0.3, 0.6, 0.7, 0.85, 0.88, 0.95, 1.0])
        every = {(x, y) for i, x in enumerate(sorted(vals)) for y in sorted(vals)[i + 1:]
                 if difflib.SequenceMatcher(None, y, x).ratio() >= th}
        assert {(x, y) for x, y, _ in similar_pairs(vals, th)} == every


def test_an_override_on_an_id_merged_in_this_run_applies_at_once():
    rs = [rec("sap", "1", 1, "pump", ids=[("tag", "A")]), rec("sap", "2", 2, "pump", ids=[("tag", "B")])]
    first = resolve(rs, ONTO, mint=ids())
    loser = first["crosswalk"]["sap:2"]
    joined = [rs[0], rec("sap", "2", 2, "pump", ids=[("tag", "B"), ("tag", "A")])]
    out = resolve(joined, ONTO, previous=first["crosswalk"], history={i: None for i in first["entities"]},
                  overrides={loser: {"status": "set by hand"}}, mint=ids())
    assert out["merged"] == {loser: first["crosswalk"]["sap:1"]}
    (e,) = out["entities"].values()
    assert e["attributes"]["status"] == "set by hand"
