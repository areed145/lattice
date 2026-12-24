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


def test_a_join_made_after_a_split_puts_nobody_out(store):
    """x, the earlier record, stands for the split-off one's thing: joining the two things still ends the split"""
    store.put_records(
        "crm", [{"source": "x", "key": "1", "kind": "organization", "name": "X"}]
    )
    thing(store, "abc")
    split(store, "c:1")
    store.decide("crm", "x:1", "c:1", True)
    store.decide(
        "crm", store.resolve_one("crm", "c:1"), store.resolve_one("crm", "a:1"), True
    )
    assert groups(store) == [["a:1", "b:1", "c:1", "x:1"]]
    assert not [d for d in store.decisions("crm") if d["split"]]


def test_a_join_across_a_split_in_one_batch_puts_nobody_out(store):
    store.put_records(
        "crm", [{"source": "x", "key": "1", "kind": "organization", "name": "X"}]
    )
    thing(store, "abc")
    split(store, "c:1")
    store.decide_many(
        "crm",
        [
            {"a": "x:1", "b": "c:1", "same": True},
            {"a": "x:1", "b": "a:1", "same": True},
        ],
    )
    assert groups(store) == [["a:1", "b:1", "c:1", "x:1"]]


def test_putting_a_companion_back_does_not_bring_the_rest(store):
    """d was in the thing only through e: joining the two again says nothing about b and c"""
    thing(store, "bce")
    store.put_records(
        "crm", [{"source": "d", "key": "1", "kind": "organization", "name": "D"}]
    )
    store.decide("crm", "e:1", "d:1", True)
    out = split(store, "e:1")
    assert len(out["rest"]) == 2
    store.decide("crm", "e:1", "d:1", True)
    assert groups(store) == [["b:1", "c:1"], ["d:1", "e:1"]]
    assert (
        store.undecide("crm", out["id"])["removed"] == 2
    )  # what is left of the split is still one
    assert groups(store) == [["b:1", "c:1", "d:1", "e:1"]]


def test_a_join_after_two_splits_puts_nobody_out(store):
    thing(store, "bc")
    store.put_records(
        "crm",
        [{"source": s, "key": "1", "kind": "organization", "name": s} for s in "de"],
    )
    store.decide("crm", "e:1", "d:1", True)
    store.decide("crm", "d:1", "c:1", True)
    split(store, "e:1")
    split(store, "d:1")
    store.decide("crm", "b:1", "e:1", True)
    assert ["b:1", "c:1"] == [
        r for g in groups(store) if "b:1" in g for r in g if r[0] in "bc"
    ]
    assert store.resolve_one("crm", "b:1") == store.resolve_one("crm", "e:1")


def test_a_batch_follows_each_thing_it_reaches(store):
    thing(store, "abc")
    store.put_records(
        "crm",
        [
            {
                "source": s,
                "key": "1",
                "kind": "organization",
                "name": s,
                "identifiers": [["phone", s]],
            }
            for s in "wx"
        ],
    )
    split(store, "c:1")
    store.decide("crm", "c:1", "w:1", True)
    store.decide_many(
        "crm",
        [
            {"a": "x:1", "b": "w:1", "same": True},
            {"a": "x:1", "b": "a:1", "same": True},
        ],
    )
    assert groups(store) == [["a:1", "b:1", "c:1", "w:1", "x:1"]]


@pytest.mark.parametrize("renamed", [False, True])
def test_undoing_an_earlier_split_does_not_undo_a_later_one(store, renamed):
    """a held b and c: both ties can't come back while b and c are kept apart, so one waits for that split's undo"""
    store.put_records(
        "crm",
        [{"source": s, "key": "1", "kind": "organization", "name": s} for s in "abc"],
    )
    for x, y in ("ab", "ac", "bc"):
        store.decide("crm", f"{x}:1", f"{y}:1", True, by="bo")
    one, two = split(store, "a:1"), split(store, "b:1")
    store.undecide("crm", one["id"])
    c = "c:1"
    if renamed:
        store.put_records(
            "crm",
            [
                {
                    "source": "c",
                    "key": "2",
                    "previous_keys": ["1"],
                    "kind": "organization",
                    "name": "c",
                }
            ],
        )
        c = "c:2"
    assert groups(store) == [["a:1", "b:1"], [c]]
    store.undecide("crm", two["id"])
    assert groups(store) == [["a:1", "b:1", c]]
    assert sorted(
        (d["a"], d["b"], d["same"], d["by"]) for d in store.decisions("crm")
    ) == [("a:1", "b:1", True, "bo"), ("a:1", c, True, "bo"), ("b:1", c, True, "bo")]


def test_a_deleted_record_ties_nobody(store):
    """o held c and s. With o gone, joining c with something else says nothing about s, which was split off"""
    thing(store, "cs")
    store.put_records(
        "crm",
        [{"source": s, "key": "1", "kind": "organization", "name": s} for s in "oh"],
    )
    store.decide("crm", "o:1", "c:1", True)
    store.decide("crm", "o:1", "s:1", True)
    store.delete_record("crm", "o", "1")
    split(store, "s:1")
    store.decide("crm", "c:1", "h:1", True)
    assert groups(store) == [["c:1", "h:1"], ["s:1"]]
    assert [d["split"] for d in store.decisions("crm") if not d["same"]] != [None]


@pytest.mark.parametrize("copied", [False, True])
def test_undo_gives_back_a_same_that_already_overruled_a_different(store, copied):
    store.put_records(
        "crm",
        [{"source": s, "key": "1", "kind": "organization", "name": s} for s in "abc"],
    )
    store.decide("crm", "a:1", "c:1", False)
    store.decide("crm", "b:1", "c:1", True)
    store.decide("crm", "a:1", "b:1", True)
    was = [(d["a"], d["b"], d["same"]) for d in store.decisions("crm")]
    assert groups(store) == [["a:1", "b:1", "c:1"]]
    split(store, "a:1")
    ns = "crm"
    if copied:
        ns = "copy"
        store.import_(ns, store.export("crm"))
    assert groups(store, ns) == [["a:1"], ["b:1", "c:1"]]
    store.undecide(ns, store.decisions(ns)[-1]["id"])
    assert groups(store, ns) == [["a:1", "b:1", "c:1"]]
    assert sorted((d["a"], d["b"], d["same"]) for d in store.decisions(ns)) == sorted(
        was
    )


def test_a_split_whose_first_decision_is_gone_can_still_be_undone(store):
    """an earlier version undoes a split one decision at a time, the first one first"""
    refs = thing(store)
    out = split(store, "a:1")
    store.db.execute("DELETE FROM decision WHERE id=?", (out["id"],))
    assert store.undecide("crm", out["id"])["removed"] == 2
    assert store.decisions("crm") == [] and groups(store) == [refs]


def test_a_failed_split_leaves_no_trace(store, monkeypatch):
    refs = thing(store)
    eid = store.resolve_one("crm", "a:1")
    real, calls = store._changed, []

    def fail_once(ns):  # late: the new entity is made by now
        real(ns)
        calls.append(ns)
        if len(calls) == 1:
            raise RuntimeError("disk")

    monkeypatch.setattr(store, "_changed", fail_once)
    with pytest.raises(RuntimeError):
        split(store, "a:1")
    monkeypatch.undo()
    assert store.decisions("crm") == [] and groups(store) == [refs]
    assert (
        store.resolve_one("crm", "a:1") == eid and store.resolve("crm")["entities"] == 1
    )


def test_a_split_needs_a_record_not_a_thing(store):
    thing(store)
    eid = store.resolve_one("crm", "a:1")
    with pytest.raises(Invalid, match="source:key"):
        store.split("crm", eid, eid)


def test_an_upgrade_stopped_half_way_finishes_on_the_next_start(tmp_path):
    path = str(tmp_path / "half.db")
    s = Store(path)
    thing(s, "abc")
    s.db.execute("ALTER TABLE decision DROP COLUMN replaced")
    s.db.close()
    s = Store(path)
    split(s, "a:1")
    assert groups(s) == [["a:1"], ["b:1", "c:1"]]
    s.db.close()
