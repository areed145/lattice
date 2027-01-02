"""Hierarchies, the indexed relation ends they walk, and the review queue."""
import io
import json

import pytest

from lattice.ontology import Ontology, validate
from lattice.store import Invalid, NotFound, Store

PLANT = {
    "kinds": {"facility": {}, "system": {}, "tag": {}},
    "relations": {"part_of": {}, "flows_to": {}},
    "identifiers": {"tag_key": {"match": "exact", "normalize": ["upper", "alnum"]},
                    "desc": {"match": "suggest", "normalize": ["lower", "alnum"]}},
    "hierarchies": {"physical": {"relations": ["part_of"], "max_depth": 3,
                                 "kinds": {"system": {"parents": ["facility"], "required": True},
                                           "tag": {"parents": ["system", "tag"], "required": True}}}},
}


def plant(s: Store, extra_rels=(), extra_recs=()):
    s.set_ontology("p", PLANT)
    recs = [{"key": "F", "kind": "facility", "name": "Osprey", "identifiers": {"tag_key": "F"}},
            {"key": "S1", "kind": "system", "name": "Oil export", "identifiers": {"tag_key": "S1"}},
            {"key": "S2", "kind": "system", "name": "Gas", "identifiers": {"tag_key": "S2"}}]
    recs += [{"key": f"P{i}", "kind": "tag", "name": f"Pump {i}", "identifiers": {"tag_key": f"P{i}"}} for i in range(5)]
    recs += [{"key": "PT0", "kind": "tag", "name": "Pump 0 pressure", "identifiers": {"tag_key": "PT0"}}]
    s.put_records("p", recs + list(extra_recs), source="sap", replace=True)
    rels = [{"type": "part_of", "from": "sap:S1", "to": "sap:F"}, {"type": "part_of", "from": "sap:S2", "to": "sap:F"},
            {"type": "part_of", "from": "sap:PT0", "to": "tag_key=P0"}]
    rels += [{"type": "part_of", "from": f"sap:P{i}", "to": "sap:S1" if i < 4 else "sap:S2"} for i in range(5)]
    s.put_relations("p", rels + list(extra_rels), source="sap", replace=True)
    return s


def eid(s, ref):
    return s.resolve_one("p", ref)


def test_hierarchies_validate():
    assert validate(PLANT) == []
    bad = {"hierarchies": {"h": {"relations": "part of", "direction": "sideways", "max_depth": 0,
                                 "kinds": {"tag": {"parents": "system", "required": "yes", "x": 1}}}}}
    errs = validate(bad)
    assert any("relations" in e for e in errs) and any("direction" in e for e in errs) and any("max_depth" in e for e in errs)
    assert any("parents" in e for e in errs) and any("required" in e for e in errs) and any("unknown key x" in e for e in errs)
    o = Ontology({"relations": {"subsidiary_of": {"hierarchy": True}}})
    assert o.hierarchy() == ("subsidiary_of", {**o.hierarchies["subsidiary_of"]})
    with pytest.raises(KeyError):
        Ontology({}).hierarchy()


def test_one_hierarchy_is_the_physical_one():
    def physical(**hs):
        return Ontology({"hierarchies": {n: {"relations": ["r"], **h} for n, h in hs.items()}}).physical

    assert physical(flow={"contains": False}, routes={"single_parent": False}, equipment={}, gates={}) == "equipment"
    assert physical(flow={"contains": False}, routes={"single_parent": False}) == "routes"
    assert physical(flow={"contains": False}) is None and physical() is None


def test_relation_ends_are_stored_and_follow_merges(store):
    plant(store)
    r = {x["from"]: x for x in store.relations("p")["relations"]}
    assert r["sap:PT0"]["to_entity"] == eid(store, "sap:P0")            # an identifier end, mapped once
    # another source names pump 0 too: it joins, and the stored ends still name the live entity
    store.put_records("p", [{"key": "M-P0", "kind": "tag", "name": "PUMP 0", "identifiers": {"tag_key": "p0"}}], source="maximo")
    store.put_relations("p", [{"type": "flows_to", "from": "maximo:M-P0", "to": "sap:P1"}], source="maximo")
    got = store.relations("p", entity=eid(store, "sap:P0"))
    assert got["total"] == 3 and {x["type"] for x in got["relations"]} == {"part_of", "flows_to"}
    old = store.db.execute("SELECT from_entity, to_entity FROM relation WHERE type='flows_to'").fetchone()
    store.decide("p", "maximo:M-P0", "sap:P0", same=False)            # split it back off
    new = store.db.execute("SELECT from_entity, to_entity FROM relation WHERE type='flows_to'").fetchone()
    assert old[0] != new[0] and new[0] == eid(store, "maximo:M-P0")


def test_an_older_database_gets_its_relation_ends(tmp_path):
    path = str(tmp_path / "old.db")
    s = plant(Store(path))
    s.db.execute("UPDATE relation SET from_entity=NULL, to_entity=NULL")
    s.db.execute("DROP INDEX relation_from")
    s.db.execute("DROP INDEX relation_to")
    s.db.execute("ALTER TABLE relation DROP COLUMN from_entity")
    s.db.execute("ALTER TABLE relation DROP COLUMN to_entity")
    s.db.close()
    s = Store(path)
    assert all(r["from_entity"] and r["to_entity"] for r in s.relations("p")["relations"])


def test_tree_and_path(store):
    plant(store)
    t = store.tree("p", depth=3, limit=2)
    (root,) = t["roots"]
    assert root["name"] == "Osprey" and root["children_total"] == 2
    oil = next(c for c in root["children"] if c["name"] == "Oil export")
    assert oil["children_total"] == 4 and len(oil["children"]) == 2 and oil["more"] == 2 and oil["kinds"] == {"tag": 4}
    pump0 = next(c for c in oil["children"] if c["name"] == "Pump 0")
    assert pump0["children"][0]["name"] == "Pump 0 pressure"
    sub = store.tree("p", "sap:S2", depth=1)
    assert [c["name"] for c in sub["roots"][0]["children"]] == ["Pump 4"]
    p = store.path("p", "sap:PT0")
    assert [[n["name"] for n in x] for x in p["paths"]] == [["Osprey", "Oil export", "Pump 0", "Pump 0 pressure"]]
    assert p["paths"][0][-1]["via"] == "part_of"
    adhoc = store.path("p", "sap:PT0", types="part_of")              # any relation types, no hierarchy declared
    assert len(adhoc["paths"][0]) == 4
    with pytest.raises(NotFound):
        store.tree("p", hierarchy="nope")


def test_a_call_that_names_no_hierarchy_gets_the_physical_one(store):
    one = {"relations": ["part_of"]}
    flow = {"relations": ["flows_to"], "single_parent": False, "contains": False}
    both = Ontology({"kinds": {"pump": {}}, "relations": {"part_of": {}, "flows_to": {}}, "hierarchies": {"flow": flow, "equipment": one}})
    assert both.hierarchy()[0] == "equipment" and both.hierarchy("flow")[0] == "flow"
    store.set_ontology("plant", both.doc)
    assert store.tree("plant")["hierarchy"] == "equipment"
    assert Ontology({"relations": {"flows_to": {}}, "hierarchies": {"flow": flow}}).hierarchy()[0] == "flow"
    with pytest.raises(KeyError, match="flow, lift"):  # neither says what is part of what
        Ontology({"relations": {"flows_to": {}}, "hierarchies": {"flow": flow, "lift": flow}}).hierarchy()


def test_a_hierarchy_says_whether_what_is_under_a_thing_is_in_it():
    """A well is under the sales meter its gas ends at, and isn't part of it (#160)."""
    rels = {"part_of": {"hierarchy": True}, "flows_to": {}}
    o = Ontology({"relations": rels, "hierarchies": {"parts": {"relations": ["part_of"]},
                                                     "flow": {"relations": ["flows_to"], "contains": False}}})
    assert {n: h["contains"] for n, h in o.hierarchies.items()} == {"part_of": True, "parts": True, "flow": False}
    assert o.physical == "part_of"
    errs = validate({"relations": rels, "hierarchies": {"flow": {"relations": ["flows_to"], "contains": "no"}}})
    assert errs == ["hierarchies.flow.contains: true or false"]


def test_hierarchy_rules(store):
    plant(store, extra_rels=[{"type": "part_of", "from": "sap:P3", "to": "sap:S2"},        # two parents
                             {"type": "part_of", "from": "sap:S2", "to": "sap:P4"},        # a system under its own tag: a cycle
                             {"type": "part_of", "from": "sap:L1", "to": "sap:L2"},        # too deep, below
                             {"type": "part_of", "from": "sap:L2", "to": "sap:L3"},
                             {"type": "part_of", "from": "sap:L3", "to": "sap:PT0"}],
          extra_recs=[{"key": "ORPHAN", "kind": "tag", "name": "Lonely"}] +
                     [{"key": f"L{i}", "kind": "tag", "name": f"Level {i}"} for i in (1, 2, 3)])
    c = store.hierarchy_check("p", "physical")
    rules = {(p["rule"], p["name"]) for p in c["problems"]}
    assert ("parents", "Pump 3") in rules and ("parents", "Gas") in rules
    assert ("parent_kind", "Gas") in rules
    assert ("orphan", "Lonely") in rules
    assert any(r == "cycle" for r, _ in rules)
    assert any(r == "depth" for r, _ in rules)
    assert store.path("p", "sap:P4")["cycle"]                            # a walk up a cycle stops
    issues = store.issues("p", types=["hierarchy"])
    assert issues and all(i["type"] == "hierarchy" for i in issues)
    summary = store.hierarchies("p")[0]
    assert summary["problems"] == c["total"] and summary["by_rule"]["orphan"] == 1
    # fixing the source clears them
    plant(store)
    assert store.hierarchy_check("p", "physical")["total"] == 0


def test_dated_relations_and_at(store):
    plant(store, extra_rels=[{"type": "part_of", "from": "sap:P3", "to": "sap:S2", "valid_to": "2020-01-01"}])
    assert store.hierarchy_check("p")["total"] == 0                      # the old parent has ended
    assert len(store.path("p", "sap:P3", at="2019-06-01")["paths"]) == 2  # but then it had two


def suggest(s: Store):
    s.set_ontology("p", PLANT)
    recs = [{"key": f"A{i}", "kind": "tag", "name": f"Pump {i}", "identifiers": {"desc": f"pump {i}"}} for i in range(4)]
    recs += [{"key": "X", "kind": "system", "name": "Pump system", "identifiers": {"desc": "pump system"}}]
    s.put_records("p", recs, source="sap")
    s.put_records("p", [{"key": f"B{i}", "kind": "tag", "name": f"PUMP {i}", "identifiers": {"desc": f"PUMP {i}"}} for i in range(3)]
                  + [{"key": "Y", "name": "pump system", "identifiers": {"desc": "pump system"}}], source="ner")
    s.put_relations("p", [{"type": "flows_to", "from": "sap:A2", "to": f"sap:A{i}"} for i in (0, 1, 3)], source="sap")
    return s


def test_queue_filters_sorts_and_facets(store):
    suggest(store)
    q = store.queue("p")
    assert q["open"] == q["total"] == 4
    assert q["facets"]["kind"] == {"tag": 3, "system": 1} and q["facets"]["source"] == {"ner": 4, "sap": 4}
    assert store.queue("p", kind="tag")["total"] == 3
    assert store.queue("p", kind="system")["total"] == 1                # the side with no kind counts
    assert store.queue("p", source="nope")["total"] == 0
    assert store.queue("p", band="high")["total"] == 4 and store.queue("p", band="low")["total"] == 0
    first = store.queue("p", sort="impact", limit=1)["items"][0]
    assert {first["a_name"], first["b_name"]} == {"Pump 2", "PUMP 2"}   # the most relations at stake
    assert all(i["since"] and i["key"] == f"{i['a']}|{i['b']}" for i in store.queue("p")["items"])
    with pytest.raises(Invalid):
        store.queue("p", sort="random")
    page = store.queue("p", limit=2, offset=2)
    assert len(page["items"]) == 2 and page["total"] == 4


def test_queue_changes_say_why_a_pair_closed(store):
    suggest(store)
    opened = store.queue_changes("p")
    assert [c["change"] for c in opened] == ["open"] * 4
    items = {i["a_name"].lower(): i for i in store.queue("p")["items"]}
    one, two = items["pump 0"], items["pump 1"]
    store.decide("p", one["a"], one["b"], same=True, by="ana")
    store.decide("p", two["a"], two["b"], same=False, by="ana")
    closed = store.queue_changes("p", since=opened[-1]["seq"])
    why = {c["key"]: c for c in closed}
    assert why[one["key"]]["reason"] == "joined" and why[one["key"]]["cause"]["by"] == "ana"
    assert why[two["key"]]["reason"] == "kept_apart"
    assert store.queue("p")["open"] == 2
    # the queue survives a restart without a resolve
    s2 = Store.__new__(Store)
    s2.__dict__.update(store.__dict__)
    s2._suggest, s2._queue = {}, {}
    assert s2.queue("p")["open"] == 2


def test_api_routes(loaded):
    from lattice import client
    lt = client.Lattice("http://testserver", "crm")
    q = lt.queue(kind="organization")
    assert q["total"] == 1 and q["items"][0]["band"] == "high"
    assert lt.queue_changes()[0]["change"] == "open"
    assert lt.hierarchies() == []
    with pytest.raises(client.LatticeError) as e:
        lt.tree()
    assert e.value.status == 400
    t = lt.tree(type="works_at")
    assert t["roots"][0]["name"] == "Northwind" and t["roots"][0]["children"][0]["name"] == "Ana Trujillo"
    p = lt.path("crm:P-1", type="works_at")
    assert [n["name"] for n in p["paths"][0]] == ["Northwind", "Ana Trujillo"]


def test_hierarchy_views_and_console(run):
    (run.tmp / "o.json").write_text(json.dumps(PLANT))
    import yaml
    (run.tmp / "o.yaml").write_text(yaml.safe_dump(PLANT))
    assert run("ontology", "apply", run.tmp / "o.yaml", "-n", "p")[0] == 0
    recs = [{"key": "F", "kind": "facility", "name": "Osprey"}, {"key": "S1", "kind": "system", "name": "Oil export"}]
    recs += [{"key": f"P{i}", "kind": "tag", "name": f"Pump {i}", "identifiers": {"desc": f"pump {i}"}} for i in range(4)]
    recs += [{"key": "Q0", "kind": "tag", "name": "pump 0", "identifiers": {"desc": "PUMP 0"}}]
    (run.tmp / "sap.json").write_text(json.dumps(recs))
    rels = [{"type": "part_of", "from": "sap:S1", "to": "sap:F"}] + \
           [{"type": "part_of", "from": f"sap:P{i}", "to": "sap:S1"} for i in range(4)]
    (run.tmp / "rels.json").write_text(json.dumps(rels))
    assert run("-n", "p", "push", "records", "sap", run.tmp / "sap.json")[0] == 0
    assert run("-n", "p", "push", "relations", "sap", run.tmp / "rels.json")[0] == 0
    from rich.console import Console

    from lattice import client, console as C
    lt = client.Lattice("http://testserver", "p")

    def show(view):
        con = Console(width=140, record=True, file=open(__import__("os").devnull, "w"))
        con.print(view)
        return con.export_text()
    assert "Osprey" in (out := show(C.tree_view(lt.tree(limit=2)))) and "Pump 0" in out and "2 more tags" in out
    assert "Osprey  ›  Oil export  ›  Pump 1" in show(C.path_view(lt.path("sap:P1")))
    assert "with no parent" in show(C.hierarchies_view(lt.hierarchies()))        # Q0 has no system
    assert "pump 0" in show(C.hierarchy_check_view(lt.hierarchy_check("physical")))
    q = lt.queue()
    assert "1 open" in (out := show(C.queue_view(q))) and "Pump 0" in out
    code, out, _ = run("-n", "p", "events", "--queue")
    assert code == 0 and "open" in out
    rep = lt.ontology_report()
    assert "Hierarchy" in (out := show(C.schema_tree(rep["ontology"], rep, "p"))) and "─part_of→" in out
    assert "← part_of" in show(C.neighbors_view(lt.neighbors(lt.lookup("sap:S1"))))
    out = show(C.issues_table(lt.issues(types=["hierarchy"])))
    assert "physical" in out and "not joined" not in out

    import asyncio

    from lattice.tui import LatticeTUI

    async def go():                                                       # the console's Tree and Issues tabs
        app = LatticeTUI(lt, by="t", refresh=0, splash=False, namespaces=["p"])
        async with app.run_test(size=(140, 44)) as pilot:
            from test_tui import settle
            await settle(app, pilot)
            await pilot.press("3")
            await settle(app, pilot)
            tree = app.query_one("#htree")
            assert "Osprey" in str(tree.root.children[0].label)
            assert "with no parent" in app.query_one("#issues-panel").plain
    asyncio.run(go())


def two_sources(s: Store) -> Store:
    """the plant, with a second source that names some of the same things and puts them in the same places"""
    plant(s)
    s.put_records("p", [{"key": k, "kind": kind, "name": k, "identifiers": {"tag_key": k}}
                        for k, kind in (("F", "facility"), ("S1", "system"), ("P0", "tag"), ("PT0", "tag"))], source="maximo")
    s.put_relations("p", [{"type": "part_of", "from": f"maximo:{a}", "to": f"maximo:{b}"}
                          for a, b in (("S1", "F"), ("P0", "S1"), ("PT0", "P0"))], source="maximo")
    return s


def test_two_sources_that_agree_are_one_link(store):
    two_sources(store)
    (root,) = store.tree("p", depth=3)["roots"]
    assert sorted(c["name"] for c in root["children"]) == ["Gas", "Oil export"]
    assert root["children_total"] == 2 and root["kinds"] == {"system": 2} and root["more"] == 0
    oil = next(c for c in root["children"] if c["name"] == "Oil export")
    assert [c["name"] for c in oil["children"]] == ["Pump 0", "Pump 1", "Pump 2", "Pump 3"] and oil["children_total"] == 4
    assert not any(c.get("seen") for c in root["children"] + oil["children"])
    few = store.tree("p", "sap:S1", depth=1, limit=2)["roots"][0]      # the limit counts things, not relations
    assert [c["name"] for c in few["children"]] == ["Pump 0", "Pump 1"] and few["more"] == 2
    p = store.path("p", "sap:PT0")
    assert [[n["name"] for n in x] for x in p["paths"]] == [["Osprey", "Oil export", "Pump 0", "Pump 0 pressure"]]
    assert store.hierarchy_check("p", "physical")["stats"]["edges"] == 8
    assert store.relations("p", entity=eid(store, "sap:PT0"))["total"] == 2      # each source's own is still there


def test_two_different_parents_still_show_under_both(store):
    two_sources(store)
    store.put_relations("p", [{"type": "part_of", "from": "maximo:P0", "to": "sap:S2"}], source="maximo")
    (root,) = store.tree("p", depth=2)["roots"]
    under = {c["name"]: [k["name"] for k in c["children"]] for c in root["children"]}
    assert "Pump 0" in under["Gas"] and under["Oil export"].count("Pump 0") == 1
    assert len(store.path("p", "sap:PT0")["paths"]) == 2
    assert store.hierarchy_check("p", "physical")["by_rule"] == {"parents": 1}


def test_a_second_parent_is_found_above_links_said_twice(store):
    """copies of one path used to fill the 20 that path returns"""
    store.set_ontology("p", {**PLANT, "hierarchies": {"physical": {"relations": ["part_of"]}}})
    recs = [{"key": f"T{i}", "kind": "tag", "name": f"T{i}", "identifiers": {"tag_key": f"T{i}"}} for i in range(8)]
    for src in ("sap", "maximo"):
        store.put_records("p", recs, source=src)
        store.put_relations("p", [{"type": "part_of", "from": f"{src}:T{i}", "to": f"{src}:T{i + 1}"} for i in range(6)], source=src)
    store.put_relations("p", [{"type": "part_of", "from": "sap:T0", "to": "sap:T7"}], source="sap")
    assert sorted(p[0]["name"] for p in store.path("p", "sap:T0")["paths"]) == ["T6", "T7"]


def test_neighbors_view_draws_a_link_once(store):
    from rich.console import Console

    from lattice import console as C

    two_sources(store)

    def show(view):
        c = Console(width=120, file=io.StringIO())
        c.print(view)
        return c.file.getvalue()

    out = show(C.neighbors_view(store.neighbors("p", eid(store, "sap:S1"))))
    assert "→ part_of  1" in out and "← part_of  4" in out
    seen = show(C.entity_view(store.entity("p", eid(store, "sap:PT0"))))
    assert "source" in seen and "maximo" in seen.split("Relations (2)")[1]
    r = [("a", {}), ("b", {"valid_from": "2020"}), ("a", {"valid_from": "2021", "valid_to": "2022"}), ("b", {"valid_from": "2020"})]
    assert C.by_thing(r) == [("a", ""), ("b", "2020")]      # a says it with no dates: always


def test_a_lookup_seeks_the_things_it_was_asked_for(store):
    """grouping the links once made SQLite walk every relation in the namespace for each step of a path"""
    two_sources(store)
    _, spec = store._hier_spec("p")
    ran, q = [], store.q
    store.q = lambda sql, *a: ran.append((sql, a)) or q(sql, *a)
    for side in ("from_entity", "to_entity"):
        ran.clear()
        store._edges("p", spec, side, [eid(store, "sap:S1")], None)
        sql, args = next(x for x in ran if "ROW_NUMBER" in x[0])
        plan = [r["detail"] for r in q("EXPLAIN QUERY PLAN " + sql, *args)]
        assert any(f"ns=? AND {side}=?" in d for d in plan), plan


def test_hierarchies_keep_the_order_they_were_written_in(tmp_path):
    """The physical one is the first, and after a restart they came in the order of the alphabet."""
    doc = {"kinds": {"pump": {}}, "relations": {"part_of": {}, "gated_by": {}},
           "hierarchies": {"equipment": {"relations": ["part_of"]}, "access": {"relations": ["gated_by"]}}}
    store = Store(str(tmp_path / "l.db"))
    store.set_ontology("p", doc | {"hierarchies": dict(sorted(doc["hierarchies"].items()))})    # as one from before is
    assert store.ontology("p").physical == "access"
    store.set_ontology("p", doc)
    again = Store(str(tmp_path / "l.db")).ontology("p")
    assert list(again.hierarchies) == ["equipment", "access"] and again.physical == "equipment" and again.doc == doc


def test_an_ontology_file_gives_a_sorted_one_its_order_back(tmp_path):
    from lattice import config
    from lattice.app import create_app

    (tmp_path / "o.yaml").write_text("relations: {part_of: {}}\nhierarchies: {equipment: {relations: [part_of]}, access: {relations: [part_of]}}\n")
    store = Store(str(tmp_path / "l.db"))
    one = {"relations": ["part_of"]}
    store.set_ontology("p", {"relations": {"part_of": {}}, "hierarchies": {"access": one, "equipment": one}})
    create_app(config.Config(data_dir=str(tmp_path), namespaces={"p": {"ontology_file": str(tmp_path / "o.yaml")}}), store)
    assert store.ontology("p").physical == "equipment"
