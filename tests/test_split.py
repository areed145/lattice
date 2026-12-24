"""Splitting a record off a thing: the one asked for leaves, the rest stay together, and one undo takes it back."""

import itertools
import sqlite3

import pytest

from lattice.store import Invalid, NotFound, Store

NAMES = ("a", "b", "c", "d")


def thing(store, names=NAMES, ns="crm", **more):
    """one thing: a record from each source, all with one domain -> its records"""
    for n in names:
        store.put_records(
            ns,
            [
                {
                    "source": n,
                    "key": "1",
                    "kind": "organization",
                    "name": n.upper(),
                    "identifiers": [["domain", "one.example"]],
                    **more,
                }
            ],
        )
    return [f"{n}:1" for n in names]


def groups(store, ns="crm"):
    """who is with whom, whatever the ids"""
    by: dict = {}
    for r in store.records(ns, limit=1000)["records"]:
        by.setdefault(r["entity"], set()).add(r["ref"])
    return sorted(sorted(x) for x in by.values())


def rows(store, ns="crm"):
    """the stored decisions, without their ids"""
    return sorted(
        tuple(r)
        for r in store.db.execute(
            "SELECT a, b, same, by, why, at, split, replaced FROM decision WHERE ns=?",
            (ns,),
        )
    )


def split(store, ref, ns="crm", **kw):
    return store.split(ns, store.resolve_one(ns, ref), ref, by="ana", **kw)


@pytest.mark.parametrize("who", NAMES)
def test_the_record_asked_for_is_the_one_that_leaves(store, who):
    refs = thing(store)
    out = split(store, f"{who}:1", why="another firm")
    rest = [r for r in refs if r != f"{who}:1"]
    assert groups(store) == sorted([rest, [f"{who}:1"]])
    assert out["record"] == f"{who}:1" and out["entity"] == store.resolve_one(
        "crm", f"{who}:1"
    )
    assert out["rest"] == [store.resolve_one("crm", rest[0])]
    store.resolve("crm", full=True)  # and a whole resolve agrees
    assert groups(store) == sorted([rest, [f"{who}:1"]])
    assert store.issues("crm") == []  # the split working is not an issue


@pytest.mark.parametrize("first,second", list(itertools.permutations(NAMES, 2)))
def test_two_splits_one_after_the_other_and_back(store, first, second):
    refs = thing(store)
    before = rows(store)
    one = split(store, f"{first}:1")
    middle = groups(store)
    two = split(store, f"{second}:1")
    rest = [r for r in refs if r[0] not in (first, second)]
    apart = sorted([rest, [f"{first}:1"], [f"{second}:1"]])
    assert groups(store) == apart
    store.resolve("crm", full=True)
    assert groups(store) == apart
    store.undecide("crm", two["id"])
    assert groups(store) == middle
    store.undecide("crm", one["id"])
    assert groups(store) == [refs] and rows(store) == before
    # undone the other way round, the second split still stands; the first record joins one side of it
    one, two = split(store, f"{first}:1"), split(store, f"{second}:1")
    store.undecide("crm", one["id"])
    now = groups(store)
    assert len(now) == 2 and any(
        set(rest) <= set(g) and f"{second}:1" not in g for g in now
    )


def test_any_row_of_a_split_undoes_all_of_it(store):
    refs = thing(store)
    out = split(store, "b:1")
    ds = store.decisions("crm")
    assert [(d["a"], d["b"], d["same"], d["split"]) for d in ds] == [
        ("b:1", r, False, out["id"]) for r in ("a:1", "c:1", "d:1")
    ]
    assert store.undecide("crm", ds[-1]["id"])["removed"] == 3
    assert store.decisions("crm") == [] and groups(store) == [refs]


def test_a_split_takes_the_place_of_a_same_decision_and_undo_gives_it_back(store):
    store.put_records(
        "crm",
        [{"source": s, "key": "1", "kind": "organization", "name": s} for s in "abc"],
    )
    store.decide("crm", "a:1", "b:1", True, by="bo", why="same desk")
    store.decide("crm", "b:1", "c:1", True, by="bo")
    before = rows(store)
    split(store, "a:1")
    assert groups(store) == [["a:1"], ["b:1", "c:1"]]
    store.undecide("crm", store.decisions("crm")[-1]["id"])
    assert groups(store) == [["a:1", "b:1", "c:1"]] and rows(store) == before


def test_what_only_the_record_held_together_comes_apart_and_the_answer_says_so(store):
    store.put_records(
        "crm",
        [{"source": s, "key": "1", "kind": "organization", "name": s} for s in "abc"],
    )
    store.decide("crm", "a:1", "b:1", True)
    store.decide("crm", "a:1", "c:1", True)
    out = split(store, "a:1")
    assert groups(store) == [["a:1"], ["b:1"], ["c:1"]] and len(out["rest"]) == 2


@pytest.mark.parametrize("who", NAMES)
def test_answering_same_thing_after_a_split_joins_them_again(store, who):
    refs = thing(store)
    out = split(store, f"{who}:1")
    store.decide("crm", out["entity"], out["rest"][0], True)
    assert groups(store) == [refs]
    assert [d["same"] for d in store.decisions("crm")] == [True]


def test_answering_different_inside_a_split_leaves_the_split_whole(store):
    thing(store)
    out = split(store, "a:1")
    store.decide("crm", "a:1", "b:1", False)
    assert groups(store) == [["a:1"], ["b:1", "c:1", "d:1"]]
    assert (
        store.undecide("crm", out["id"])["removed"] == 3
    )  # the answer of its own stands
    assert [(d["a"], d["b"], d["split"]) for d in store.decisions("crm")] == [
        ("a:1", "b:1", None)
    ]


def test_a_record_split_off_does_not_join_an_earlier_split(store):
    """each one split off is its own thing, not a member of the next one that shares the identifier"""
    thing(store, "ab")
    split(store, "b:1")
    thing(store, "c")  # joins the first that has the domain: a
    assert groups(store) == [["a:1", "c:1"], ["b:1"]]
    split(store, "c:1")
    assert groups(store) == [["a:1"], ["b:1"], ["c:1"]]


def test_a_split_holds_through_a_renamed_key(store):
    thing(store)
    out = split(store, "a:1")
    store.put_records(
        "crm",
        [
            {
                "source": "a",
                "key": "2",
                "previous_keys": ["1"],
                "kind": "organization",
                "name": "A",
                "identifiers": [["domain", "one.example"]],
            }
        ],
    )
    assert groups(store) == [["a:2"], ["b:1", "c:1", "d:1"]]
    store.undecide("crm", out["id"])
    assert groups(store) == [["a:2", "b:1", "c:1", "d:1"]]


def test_a_split_that_cannot_be_is_refused_and_changes_nothing(store):
    thing(store)
    store.put_records(
        "crm", [{"source": "z", "key": "9", "kind": "organization", "name": "Z"}]
    )
    eid = store.resolve_one("crm", "a:1")
    with pytest.raises(Invalid, match="isn't one of"):
        store.split("crm", eid, "z:9")
    with pytest.raises(Invalid, match="only one record"):
        store.split("crm", store.resolve_one("crm", "z:9"), "z:9")
    with pytest.raises(NotFound):
        store.split("crm", eid, "z:404")
    assert store.decisions("crm") == []


def test_export_and_import_keep_a_split_as_one(store):
    refs = thing(store)
    store.decide("crm", "a:1", "b:1", True, by="bo")
    split(store, "a:1")
    doc = store.export("crm")
    store.decide("crm", "b:1", "c:1", True)  # so ids differ in the copy
    store.import_("copy", doc)
    assert groups(store, "copy") == [["a:1"], ["b:1", "c:1", "d:1"]]
    ds = store.decisions("copy")
    assert {d["split"] for d in ds} == {ds[0]["id"]}
    store.undecide("copy", ds[1]["id"])
    assert groups(store, "copy") == [refs]
    assert [(d["a"], d["b"], d["same"], d["by"]) for d in store.decisions("copy")] == [
        ("a:1", "b:1", True, "bo")
    ]


def test_a_database_from_before_splits_keeps_its_groups(tmp_path):
    """Two old one-pair splits of one thing left three. Read as splits, the last two would join."""
    path = str(tmp_path / "old.db")
    s = Store(path)
    refs = thing(s, "abc")
    s.db.close()
    db = sqlite3.connect(path)
    db.executescript("""
        DROP TABLE decision;
        CREATE TABLE decision (id INTEGER PRIMARY KEY AUTOINCREMENT, ns TEXT, a TEXT, b TEXT, same INTEGER, by TEXT, why TEXT, at REAL);
        INSERT INTO decision (ns, a, b, same, by, why, at) VALUES ('crm', 'b:1', 'a:1', 0, 'ana', 'split in the UI', 1);
        INSERT INTO decision (ns, a, b, same, by, why, at) VALUES ('crm', 'c:1', 'a:1', 0, 'ana', 'split in the UI', 2);""")
    db.commit()
    db.close()
    s = Store(path)
    s.resolve("crm", full=True)
    assert groups(s) == [[r] for r in refs]
    assert [d["split"] for d in s.decisions("crm")] == [None, None]
    s.undecide("crm", 2)
    assert groups(s) == [["a:1", "c:1"], ["b:1"]]
    s.db.close()
