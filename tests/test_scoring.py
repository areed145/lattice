"""Probabilistic scoring: comparison levels, the fitted model, learning from decisions, and automatic joins."""
import random

import pytest

from lattice import scoring
from lattice.ontology import Ontology
from lattice.store import Store

ONTO = {"kinds": {"person": {}}, "identifiers": {
    "email": {"match": "exact", "normalize": ["trim", "lower"], "unique": True},
    "name": {"match": "similar", "normalize": ["lower", "collapse"], "threshold": 0.85},
    "phone": {"match": "lookup", "normalize": ["digits"]},
    "dob": {"match": "lookup"}}}


def people(n_match=30, n_namesake=15, seed=3):
    """a CRM and a billing system: most billing people are CRM people (some with a typo in the name or no phone),
    the rest share a CRM person's name and nothing else"""
    rng = random.Random(seed)
    first = ["ana", "bob", "cara", "dan", "eve", "finn", "gus", "hana", "ivan", "jo"]
    last = ["smith", "jones", "trujillo", "nguyen", "garcia"]
    crm, bill = [], []
    for i in range(n_match + n_namesake):
        name = f"{rng.choice(first)} {rng.choice(last)}"
        phone, dob = f"555{rng.randint(10 ** 6, 10 ** 7 - 1)}", f"19{rng.randint(50, 99)}-0{rng.randint(1, 9)}-1{rng.randint(0, 9)}"
        crm.append({"key": f"C{i}", "kind": "person", "name": name, "identifiers": {"name": name, "phone": phone, "dob": dob}})
        if i < n_match:
            name2 = name if i % 3 else name.replace("a", "e", 1)
            ids = {"name": name2, "dob": dob, **({"phone": phone} if i % 4 else {})}
        else:
            ids = {"name": name, "phone": f"555{rng.randint(10 ** 6, 10 ** 7 - 1)}", "dob": "2001-01-01"}
        bill.append({"key": f"B{i}", "kind": "person", "name": ids["name"], "identifiers": ids})
    return crm, bill


def load(model="probabilistic", **scoring_opts):
    s = Store(":memory:")
    s.set_ontology("p", {**ONTO, "scoring": {"model": model, **scoring_opts}})
    crm, bill = people()
    s.put_records("p", crm, source="crm")
    s.put_records("p", bill, source="billing")
    return s


def truth(s, sg) -> bool:
    keys = {r["key"][1:] for r in s.records("p", limit=10 ** 6)["records"] if r["entity"] in (sg["a"], sg["b"])}
    return len(keys) == 1


def test_compare_levels():
    o = Ontology(ONTO)
    a = {"name": {"ana smith"}, "phone": {"5550100"}, "dob": {"1970-01-01"}}
    b = {"name": {"ana smyth"}, "phone": {"5550100"}, "dob": {"1980-01-01"}, "email": {"x"}}
    assert scoring.compare(a, b, o) == {"name": "close", "phone": "agree", "dob": "disagree"}     # no email on a: no evidence
    assert scoring.compare(a, {"name": {"zed"}}, o) == {"name": "disagree"}


def test_probabilistic_separates_matches_from_namesakes():
    s = load()
    sugs = s.suggestions("p", limit=10 ** 4)
    good, bad = [x for x in sugs if truth(s, x)], [x for x in sugs if not truth(s, x)]
    assert good and all(x["score"] >= 0.9 for x in good)
    assert all(x["score"] < 0.5 for x in bad)
    assert all(x["model"] == "probabilistic" and x["evidence"] for x in sugs)
    w = {(r["identifier"], r["level"]): r["weight"] for r in s.scoring_model("p")["weights"]}
    assert w[("phone", "agree")] > w[("name", "agree")] > 0 > w[("dob", "disagree")]      # a rare value counts for more


def test_rules_scoring_cant_tell_them_apart():
    s = load("rules")
    scores = {x["score"] for x in s.suggestions("p", limit=10 ** 4)}
    assert scores <= {0.9} | {x for x in scores if x < 0.9}       # one flat score for every shared value
    assert s.scoring_model("p") == {"model": "rules"}


def test_decisions_teach_the_model():
    s = load()
    before = {(r["identifier"], r["level"]): r for r in s.scoring_model("p")["weights"]}
    for sg in s.suggestions("p", limit=10 ** 4):
        if truth(s, sg) and any(e["identifier"] == "name" and e["level"] == "close" for e in sg["evidence"]):
            s.decide("p", sg["a"], sg["b"], True, by="test")
    after = s.scoring_model("p")
    assert after["labeled"] > 0
    w = {(r["identifier"], r["level"]): r for r in after["weights"]}
    assert w[("name", "close")]["m"] > before[("name", "close")]["m"]


def test_suggest_above_drops_unlikely_pairs():
    s = load(suggest_above=0.5)
    assert all(x["score"] >= 0.5 for x in s.suggestions("p", limit=10 ** 4))
    assert all(truth(s, x) for x in s.suggestions("p", limit=10 ** 4))


def test_auto_join_records_decisions_and_undo_keeps_apart():
    s = load(auto_join=0.99)
    auto = [d for d in s.decisions("p") if d["by"] == "lattice (auto_join)"]
    assert auto and all(d["same"] and d["why"].startswith("match probability") for d in auto)
    assert not any(x["score"] >= 0.99 for x in s.suggestions("p", limit=10 ** 4))
    e = s.lookup("p", auto[0]["a"])[0]
    assert s.lookup("p", auto[0]["b"]) == [e]                      # joined
    res = s.undecide("p", auto[0]["id"])
    assert res["replaced_by"]
    assert s.lookup("p", auto[0]["a"]) != s.lookup("p", auto[0]["b"])   # apart, and the next resolve keeps them so
    s.resolve("p")
    assert s.lookup("p", auto[0]["a"]) != s.lookup("p", auto[0]["b"])


def test_auto_join_leaves_what_a_person_kept_apart():
    """a record that matches both sides of a split joins one of them; joining the other is a person's to answer"""
    s = Store(":memory:")
    s.set_ontology("p", {"identifiers": {"nm": {"match": "suggest"}, "em": {"match": "lookup"}, "tag": {"match": "exact"}},
                         "scoring": {"model": "probabilistic", "auto_join": 0.9}})
    for i in range(30):
        s.put_records("p", [{"source": "z", "key": str(i), "identifiers": {"nm": f"n{i}", "em": f"m{i}"}}])
    for k in "abc":
        ids = {"tag": "1"} if k == "b" else {"tag": "1", "nm": "q", "em": "e"}
        s.put_records("p", [{"source": k, "key": "1", "identifiers": ids}])
    s.split("p", s.resolve_one("p", "c:1"), "c:1", by="ana")
    s.put_records("p", [{"source": "x", "key": "1", "identifiers": {"nm": "q", "em": "e"}}])
    a, b, c, x = (s.resolve_one("p", f"{k}:1") for k in "abcx")
    assert a == b != c and x in (a, c)
    assert [d["by"] for d in s.decisions("p") if d["same"]] == ["lattice (auto_join)"]


@pytest.mark.parametrize("bad,msg", [
    ({"model": "neural"}, "scoring.model"),
    ({"model": "probabilistic", "auto_join": 0.3}, "scoring.auto_join"),
    ({"auto_join": 0.99}, "needs model: probabilistic"),
    ({"model": "probabilistic", "suggest_above": 1}, "scoring.suggest_above"),
    ({"threshold": 1}, "unknown key threshold"),
])
def test_validation(bad, msg):
    with pytest.raises(ValueError, match=msg):
        Ontology({"scoring": bad})
