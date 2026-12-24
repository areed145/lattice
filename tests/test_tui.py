"""The console, driven by keys through Textual's test pilot against an in-process Lattice."""
import asyncio

import pytest

pytest.importorskip("textual")

from lattice import client  # noqa: E402
from lattice.tui import (  # noqa: E402
    FOCUS,
    TABS,
    LatticeTUI,
    parse_filter,
    parse_search,
    parse_values,
)


def test_parse_filter():
    assert parse_filter("kind=tag band=high min=0.8 sort=impact id=desc") == {
        "kind": "tag", "band": "high", "min_score": 0.8, "sort": "impact", "identifier": "desc"}
    assert parse_filter("organization") == {"kind": "organization"}
    with pytest.raises(ValueError):
        parse_filter("colour=red")


def test_parse_search_and_values():
    assert parse_search("north wind kind=organization source=crm") == {"q": "north wind", "kind": "organization",
                                                                       "source": "crm"}
    assert parse_search("") == {}
    with pytest.raises(ValueError):
        parse_search("colour=red")
    assert parse_values("title=Lead rank=3 tags=[1,2] notes=") == {"title": "Lead", "rank": 3, "tags": [1, 2], "notes": None}
    assert parse_values('name="Main pump" site=north') == {"name": "Main pump", "site": "north"}
    with pytest.raises(ValueError):
        parse_values("title")


async def settle(app, pilot):
    """until no worker has run for a few checks in a row (a worker's result can start another)"""
    quiet = 0
    for _ in range(200):
        await pilot.pause(0.05)
        quiet = 0 if any(not w.is_finished for w in app.workers) else quiet + 1
        if quiet >= 4:
            return


def console(lt, **kw):
    return LatticeTUI(lt, by="tester", refresh=0, splash=False, namespaces=[lt.ns], **kw)


def text(app, sel):
    w = app.query_one(sel)
    return " ".join((getattr(w, "plain", None) or str(w.render())).split())     # however it wrapped


def test_home_and_splash(loaded):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = LatticeTUI(lt, by="tester", refresh=0, splash=True)
        async with app.run_test(size=(140, 44)) as pilot:
            assert app.screen.__class__.__name__ == "SplashScreen"
            await pilot.press("space")                 # any key skips it
            await settle(app, pilot)
            assert len(app.screen_stack) == 1
            home = text(app, "#home-panel")
            assert "crm" in home and "open to anyone" in home and "Latest events" in home
            assert app.namespaces == ["crm"]
    asyncio.run(go())


def test_review_with_single_keys(loaded):
    lt = client.Lattice("http://testserver", "crm")
    assert lt.queue()["open"] == 1

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            await pilot.press("2")
            assert len(app.items) == 1
            await pilot.press("s")                     # same thing
            await settle(app, pilot)
            assert lt.queue()["open"] == 0 and app.undo_stack
            d = lt.decisions()[-1]
            assert d["same"] and d["by"] == "tester" and d["why"] == "lattice console"
            await pilot.press("u")                     # undo
            await settle(app, pilot)
            assert lt.queue()["open"] == 1 and not lt.decisions()
            await pilot.press("k")                     # skip: gone from this session's list only
            await settle(app, pilot)
            assert app.items == [] and lt.queue()["open"] == 1
            await pilot.press("g")
            await pilot.press(*"crm:P-1", "enter")
            await settle(app, pilot)
            assert app.focus_id == lt.lookup("crm:P-1")
            assert app.query_one("#tabs").active == "neighbors"
            await pilot.press("6")
            await settle(app, pilot)
            assert "Identifiers" in text(app, "#onto")
    asyncio.run(go())


def test_a_join_is_what_entities_shows_next(loaded):
    """joining the last pair says e on the Entities tab picks a value: that tab is on the joined thing"""
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            await pilot.press("2", "s")
            await settle(app, pilot)
            joined = lt.lookup("crm:C-1")
            assert not app.items and joined == lt.lookup("billing:O-9") and app.selected == joined
            await pilot.press("3")
            await settle(app, pilot)
            assert app.selected == joined == app.ents[app.query_one("#ents").cursor_row]["id"]
            await pilot.press("2", "u")                # taken back: the list has both again
            await settle(app, pilot)
            assert {lt.lookup("crm:C-1"), lt.lookup("billing:O-9")} <= {e["id"] for e in app.ents}
    asyncio.run(go())


def test_a_join_is_listed_when_a_search_leaves_it_out(loaded):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            await pilot.press("3", "slash", *"kind=person", "enter")
            await settle(app, pilot)
            await pilot.press("2", "s")
            await settle(app, pilot)
            joined = lt.lookup("crm:C-1")
            for key in ("3", "r"):                     # and a refresh keeps it there
                await pilot.press(key)
                await settle(app, pilot)
                assert [e["id"] for e in app.ents] == [joined, lt.lookup("crm:P-1")] and app.selected == joined
            await pilot.press("slash", "ctrl+u", "enter")
            await settle(app, pilot)
            assert len(app.ents) == 2                  # once, now the search has it
    asyncio.run(go())


def test_a_row_picked_while_entities_loads_stays(loaded):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt, tab="entities")
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            first, second = (e["id"] for e in app.ents[:2])
            res = lt.entities()
            app.query_one("#ents").move_cursor(row=1)
            await settle(app, pilot)
            app._show_entities(res, first, first, None)        # an answer that was on its way when it moved
            await settle(app, pilot)
            assert app.selected == second and app.query_one("#ents").cursor_row == 1
    asyncio.run(go())


def test_a_key_right_after_a_tab_key_acts_on_that_tab(loaded):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt, tab="entities")
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            app.load_neighbors(app.ents[1]["id"])
            await settle(app, pilot)
            app.action_tab("neighbors")                # before the tab says it opened
            assert app.selected == app.ents[1]["id"] != app.ents[0]["id"]
    asyncio.run(go())


@pytest.mark.parametrize("one, other", [("crm:C-1", "billing:O-9"), ("billing:O-9", "crm:C-1")])
def test_a_join_on_entities_stays_on_the_joined_thing(loaded, one, other):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 44)) as pilot:
            await settle(app, pilot)
            await pilot.press("3")
            app.query_one("#ents").move_cursor(row=[e["id"] for e in app.ents].index(lt.lookup(one)))
            await settle(app, pilot)
            await pilot.press("j", *other, "enter")
            await settle(app, pilot)
            assert lt.lookup(one) == lt.lookup(other) == app.selected
            assert app.ents[app.query_one("#ents").cursor_row]["id"] == app.selected
            pane = text(app, "#entview")               # and the pane shows it as it is now, both records
            assert "crm:C-1" in pane and "billing:O-9" in pane
    asyncio.run(go())


def test_neighbors_says_how_to_pick_a_thing(loaded):
    lt = client.Lattice("http://testserver", "crm")
    client.Lattice("http://testserver", "empty").put_ontology({"kinds": {"site": {}}})

    async def go():
        app = LatticeTUI(lt, by="tester", refresh=0, splash=False, namespaces=["crm", "empty"], tab="neighbors")
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            hint = text(app, "#nbrside")
            assert "Nothing picked yet" in hint and "3 Entities or 4 Tree, then press n" in hint
            await pilot.press("3", "n")                # a picked thing takes the hint's place
            await settle(app, pilot)
            assert app.focus_id and "Nothing picked yet" not in text(app, "#nbrside")
            await pilot.press("N")                     # another namespace: nothing is picked again
            await settle(app, pilot)
            assert app.lt.ns != "crm" and "Nothing picked yet" in text(app, "#nbrside")
    asyncio.run(go())


def test_neighbors_hint_goes_when_the_tree_fills(loaded, monkeypatch):
    lt = client.Lattice("http://testserver", "crm")
    monkeypatch.setattr(LatticeTUI, "show_entity", lambda *a, **kw: None)    # another tab's details replaced these

    async def go():
        app = console(lt, tab="neighbors")
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            assert "Nothing picked yet" in text(app, "#nbrside")
            app.load_neighbors(lt.lookup("crm:P-1"))
            await settle(app, pilot)
            assert app.query_one("#nbrs").root.children and "Nothing picked yet" not in text(app, "#nbrside")
    asyncio.run(go())


def test_entities_search_set_and_split(loaded):
    lt = client.Lattice("http://testserver", "crm")
    ana = lt.lookup("crm:P-1")

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 44)) as pilot:
            await settle(app, pilot)
            await pilot.press("3")
            assert len(app.ents) == 3
            await pilot.press("slash", *"trujillo", "enter")      # search by name
            await settle(app, pilot)
            assert [e["id"] for e in app.ents] == [ana] and app.selected == ana
            await pilot.press("e", *"title=Lead rank=3", "enter")  # set values by hand
            await settle(app, pilot)
            e = lt.entity(ana)
            assert e["attributes"]["title"] == "Lead" and e["attributes"]["rank"] == 3
            assert e["overrides"]["title"]["by"] == "tester"
            await pilot.press("e", *"title= rank=", "enter")       # and clear them
            await settle(app, pilot)
            assert lt.entity(ana)["overrides"] == {}
            await pilot.press("x", *"9", "enter")                  # not one of its records: nothing happens
            await settle(app, pilot)
            assert lt.entity(ana)["records"] == 2 and "not split" in text(app, "#status")
            await pilot.press("x", *"billing:U-5", "enter")        # split billing's record off
            await settle(app, pilot)
            assert lt.entity(ana)["records"] == 1 and lt.lookup("billing:U-5") != ana
            d = lt.decisions()[-1]
            assert not d["same"] and d["by"] == "tester"

            await pilot.press("slash", "enter")                    # every entity again
            await settle(app, pilot)
            org = lt.lookup("crm:C-1")
            app.selected = org
            await pilot.press("a", *"billing:O-9", "enter")        # keep Northwind apart from billing's northwind
            await settle(app, pilot)
            assert not lt.decisions()[-1]["same"] and lt.queue()["open"] == 0
            lt.undecide(lt.decisions()[-1]["id"])
            await pilot.press("r")
            await settle(app, pilot)

            await pilot.press("8")                                 # History: take the split back
            await settle(app, pilot)
            assert app.decs[0]["id"] == d["id"]
            await pilot.press("z", "n")                            # asked, and no
            await settle(app, pilot)
            assert lt.decisions()
            await pilot.press("r")
            await settle(app, pilot)
            await pilot.press("z", "y")
            await settle(app, pilot)
            assert not lt.decisions() and lt.entity(ana)["records"] == 2
    asyncio.run(go())


def test_joins_whose_sources_disagree(loaded):
    lt = client.Lattice("http://testserver", "crm")
    lt.decide("crm:C-1", "billing:O-9", same=True)            # Northwind and northwind: names disagree

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 44)) as pilot:
            await settle(app, pilot)
            await pilot.press("3", "c")
            await settle(app, pilot)
            assert {e["id"] for e in app.ents} == {lt.lookup("crm:C-1"), lt.lookup("crm:P-1")}
            assert all(e["records"] > 1 and e["conflicts"] for e in app.ents)
            assert "Right join?" in text(app, "#entview")
            lt.put_records("crm", [{"key": "P-2", "kind": "person", "name": "Solo"}])
            await pilot.press("c")
            await settle(app, pilot)
            assert not app.conflicts_only and "Solo" in {e["name"] for e in app.ents}
    asyncio.run(go())


def test_issues_and_namespaces(loaded):
    lt = client.Lattice("http://testserver", "crm")
    lt.put_relations("hr", [{"type": "works_at", "from": "crm:P-1", "to": "crm:missing"}])
    other = client.Lattice("http://testserver", "other")
    other.put_records("x", [{"key": "1", "name": "Only one"}])

    async def go():
        app = LatticeTUI(lt, by="tester", refresh=0, splash=False, namespaces=["crm", "other"])
        async with app.run_test(size=(140, 44)) as pilot:
            await settle(app, pilot)
            await pilot.press("7")
            await settle(app, pilot)
            assert "relation end not found" in text(app, "#issues-panel")
            await pilot.press("N")                                 # the next namespace
            await settle(app, pilot)
            assert lt.ns == "other" and [e["name"] for e in app.ents] == ["Only one"]
            assert "No issues" in text(app, "#issues-panel")
    asyncio.run(go())


@pytest.mark.parametrize("width", [48, 140])
def test_every_tab_fits_a_phone_and_a_desk(loaded, width):
    """no main list or page is wider than the screen, and each tab opens"""
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt, tab="queue")
        async with app.run_test(size=(width, 34)) as pilot:
            await settle(app, pilot)
            assert app.query_one("#tabs").active == "queue" and app.focused.id == "qtable"
            for i, tab in enumerate(TABS, 1):
                await pilot.press(str(i))
                await settle(app, pilot)
                assert app.query_one("#tabs").active == tab
                w = app.query_one(FOCUS[tab])
                assert w.region.width <= width and w.max_scroll_x == 0, tab
            home = text(app, "#home-panel")
            assert "3 entities" in home if width == 48 else "namespace entities records" in home
            assert app.query_one("#ents").row_count == 3
            await pilot.resize_terminal(188 - width, 34)            # turned, or the window dragged: the other layout
            await settle(app, pilot)
            assert len(app.query_one("#ents").columns) == (6 if width == 48 else 3)
            assert app.query_one("#ents").row_count == 3
    asyncio.run(go())


def test_brackets_in_the_data_are_only_text(loaded):
    lt = client.Lattice("http://testserver", "crm")
    lt.decide("crm:P-1", "crm:C-1", same=False, by="[/x] [b", why="[/y]")
    lt.put_ontology({"kinds": {"thing": {"label": "[/t] thing"}}, "relations": {"in": {"from": ["thing"], "to": ["thing"]}},
                     "hierarchies": {"places": {"label": "[/h] places", "relations": ["in"]}}})
    lt.put_records("crm", [{"key": "B-1", "kind": "thing", "name": "[/y] pump [garage]"}])

    async def go():
        app = console(lt, tab="history")
        app.search = {"kind": "thing"}
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            await pilot.press("z")
            await pilot.pause()
            assert "[/x] [b" in str(app.screen.query_one("Static").render())
            await pilot.press("n")
            await settle(app, pilot)
            for key, view, want in (("3", "#entview", "[/y] pump [garage]"), ("6", "#onto", "[/t] thing")):
                await pilot.press(key)
                await settle(app, pilot)
                assert want in text(app, view), view
            assert str(app.query_one("#htree").root.label) == "[/h] places"
    asyncio.run(go())


def test_the_place_is_kept_when_the_width_changes(loaded):
    """the lists change columns under the reader, not the row they act on"""
    loaded("ontology", "apply", loaded.tmp / "ontology.yaml", "-n", "other")
    lt = client.Lattice("http://testserver", "other")
    lt.put_ontology({"identifiers": {"n": {"match": "suggest"}}})
    lt.put_records("a", [{"key": f"k{i}", "kind": "x", "name": f"thing {i}", "identifiers": {"n": f"same {i}"}} for i in range(5)])
    lt.put_records("b", [{"key": f"k{i}", "kind": "x", "name": f"thing {i}", "identifiers": {"n": f"same {i}"}} for i in range(5)])

    async def go():
        app = console(lt, tab="queue")
        async with app.run_test(size=(48, 34)) as pilot:
            await settle(app, pilot)
            await pilot.press("down", "down", "down")
            before = app._current()
            assert before[0] == 3 and before[1]
            await pilot.resize_terminal(120, 34)
            assert app._current() == before
            await settle(app, pilot)
            assert app._current() == before and len(app.query_one("#qtable").columns) == 7
    asyncio.run(go())


@pytest.mark.parametrize("linked", [True, False])
def test_a_key_goes_to_another_piece(loaded, monkeypatch, linked):
    monkeypatch.setenv("OPS_OS_LINKS", "conn=:8110,lattice=:8095" if linked else "")
    opened = []
    monkeypatch.setattr(LatticeTUI, "open_url", lambda self, url, new_tab=True: opened.append(url))

    async def run():
        app = console(client.Lattice("http://testserver", "crm"))
        async with app.run_test(size=(48, 34)) as pilot:
            await settle(app, pilot)
            await pilot.press("0", "1")
            await pilot.pause()
            assert opened == (["http://testserver:8110"] if linked else [])
            await pilot.press("2")          # the console's own keys work again
            assert app.query_one("#tabs").active == "queue"

    asyncio.run(run())


def test_a_link_two_sources_give_is_drawn_once(loaded):
    lt = client.Lattice("http://testserver", "crm")
    lt.put_ontology({"kinds": {"site": {}, "area": {}}, "relations": {"part_of": {}}, "identifiers": {"name": {"unique": True}},
                     "hierarchies": {"places": {"relations": ["part_of"]}}})
    for src in ("ha", "service"):
        lt.put_records(src, [{"key": k, "kind": k, "name": n, "identifiers": {"name": n}} for k, n in (("site", "Lake"), ("area", "Garage"))])
        lt.put_relations(src, [{"type": "part_of", "from": f"{src}:area", "to": f"{src}:site"}])

    async def go():
        app = console(lt, tab="tree")
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            lake = app.query_one("#htree").root.children[0]
            assert str(lake.label).endswith("1")
            lake.expand()
            await settle(app, pilot)
            assert ["Garage" in str(n.label) for n in lake.children] == [True]
            app.load_neighbors(lake.data["id"])
            await settle(app, pilot)
            (group,) = app.query_one("#nbrs").root.children[0].children
            assert str(group.label) == "← part_of  1" and len(group.children) == 1
    asyncio.run(go())


def test_the_first_record_split_off_is_one_row_in_history(loaded):
    lt = client.Lattice("http://testserver", "crm")
    for source in "abc":
        lt.put_records(source, [{"key": "1", "kind": "organization", "name": "Pine", "identifiers": {"domain": "pine.example"}}])
    pine = lt.lookup("a:1")

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 44)) as pilot:
            await settle(app, pilot)
            await pilot.press("3")
            await settle(app, pilot)
            app.query_one("#ents").move_cursor(row=[e["id"] for e in app.ents].index(pine))
            await settle(app, pilot)
            await pilot.press("x", "1", "enter")
            await settle(app, pilot)
            assert lt.lookup("b:1") == lt.lookup("c:1") != lt.lookup("a:1")
            await pilot.press("8")
            await settle(app, pilot)
            row = [str(c) for c in app.query_one("#decs").get_row_at(0)]
            assert app.query_one("#decs").row_count == 1 and row[1:4] == ["split off", "a:1", "b:1 and 1 more"]
            await pilot.press("z", "y")
            await settle(app, pilot)
            assert not lt.decisions() and lt.lookup("a:1") == lt.lookup("b:1") == lt.lookup("c:1")
    asyncio.run(go())
