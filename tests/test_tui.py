"""The console, driven by keys through Textual's test pilot against an in-process Lattice."""
import asyncio
import threading

import pytest

pytest.importorskip("textual")

from lattice import client, console as C  # noqa: E402
from lattice.tui import (  # noqa: E402
    FOCUS,
    TABS,
    LatticeTUI,
    parse_filter,
    parse_search,
    parse_value,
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
    assert [parse_value(v) for v in ("Lead", "3", "[1,2]", '"3"', "true")] == ["Lead", 3, [1, 2], '"3"', True]


async def settle(app, pilot):
    """until no worker has run for a few checks in a row (a worker's result can start another)"""
    quiet = 0
    for _ in range(200):
        await pilot.pause(0.05)
        # a job that asks a person something waits as long as they do
        quiet = 0 if app.up.calls or any(not w.is_finished and w.group != "job" for w in app.workers) else quiet + 1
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


def test_home_says_what_needs_a_look_and_opens_it(loaded):
    lt = client.Lattice("http://testserver", "crm")
    lt.put_relations("hr", [{"type": "works_at", "from": "crm:P-1", "to": "crm:missing"}])

    async def go():
        app = console(lt)
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(app, pilot)
            for says, main in (("1 issue in crm", "issues-scroll"), ("1 suggestion to settle in crm", "qtable")):
                app.filters = {"kind": "nothing"}
                await pilot.press("1")
                assert f"{len(app.needs)} things to look at" in text(app, "#status")
                lines = ["".join(s.text for s in strip) for strip in app.screen._compositor.render_strips()]
                row = next(i for i, line in enumerate(lines) if says in line)
                assert row < 10                        # the news is at the top, with no banner over it
                await pilot.click(offset=(lines[row].index(says) + 1, row))
                await settle(app, pilot)
                assert app.query_one("#tabs").active == "review" and app.focused.id == main
            assert main != "qtable" or (app.items and not app.filters)      # the filter that hid the pair is gone
            keys = {b.binding.description for b in app.screen.active_bindings.values() if b.binding.show}
            assert {"same", "skip", "keys"} <= keys and not {"undo", "review", "palette"} & keys
            await pilot.press("left_square_bracket")
            assert app.query_one("#tabs").active == "tree"
    asyncio.run(go())


def test_the_status_line_keeps_saying_that_nothing_can_be_read(loaded, monkeypatch):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt)
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(app, pilot)

            def away():
                raise OSError("no answer")

            monkeypatch.setattr(lt, "service", away)
            await pilot.press("1", "r")
            await settle(app, pilot)
            await pilot.press("5")
            await settle(app, pilot)
            assert "no answer" in text(app, "#status")
            monkeypatch.undo()
            await pilot.press("1", "r")
            await settle(app, pilot)
            assert "to look at" in text(app, "#status")

            monkeypatch.setattr(lt, "queue", lambda **kw: away())   # one list alone: Home is read all the same
            await pilot.press("r")
            await settle(app, pilot)
            await pilot.press("4", "1")
            assert "queue: no answer" in text(app, "#status")
            monkeypatch.undo()
            await pilot.press("r")
            await settle(app, pilot)
            assert "to look at" in text(app, "#status")
    asyncio.run(go())


def test_a_source_that_only_sends_changes_is_not_late():
    day = 86400
    src = [{"source": "full", "last_sync": day, "last_update": day}, {"source": "both", "last_sync": day, "last_update": 9.5 * day},
           {"source": "changes", "last_sync": None, "last_update": 9.5 * day}]
    [(_, says)] = C.attention([{"name": "crm", "sources": src}], "crm", now=10 * day)
    assert "source full" in says.plain


def test_review_with_single_keys(loaded):
    lt = client.Lattice("http://testserver", "crm")
    assert lt.queue()["open"] == 1

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            await pilot.press("4")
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
            assert app.query_one("#tabs").active == "things" and app.connected
            await pilot.press("5")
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
            await pilot.press("4", "s")
            await settle(app, pilot)
            joined = lt.lookup("crm:C-1")
            assert not app.items and joined == lt.lookup("billing:O-9") and app.selected == joined
            await pilot.press("2")
            await settle(app, pilot)
            assert app.selected == joined == app.ents[app.query_one("#ents").cursor_row]["id"]
            await pilot.press("4", "u")                # taken back: the list has both again
            await settle(app, pilot)
            assert {lt.lookup("crm:C-1"), lt.lookup("billing:O-9")} <= {e["id"] for e in app.ents}
    asyncio.run(go())


def test_a_join_is_listed_when_a_search_leaves_it_out(loaded):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            await pilot.press("2", "slash", *"kind=person", "enter")
            await settle(app, pilot)
            await pilot.press("4", "s")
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
        app = console(lt, tab="things")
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
        app = console(lt, tab="things")
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            app.load_neighbors(app.ents[1]["id"])
            await settle(app, pilot)
            app.open_neighbors()                # before the tab says it opened
            assert app.selected == app.ents[1]["id"] != app.ents[0]["id"]
    asyncio.run(go())


@pytest.mark.parametrize("one, other", [("crm:C-1", "billing:O-9"), ("billing:O-9", "crm:C-1")])
def test_a_join_on_entities_stays_on_the_joined_thing(loaded, one, other):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 44)) as pilot:
            await settle(app, pilot)
            await pilot.press("2")
            app.query_one("#ents").move_cursor(row=[e["id"] for e in app.ents].index(lt.lookup(one)))
            await settle(app, pilot)
            await pilot.press("j", *other, "enter")
            await settle(app, pilot)
            assert lt.lookup(one) == lt.lookup(other) == app.selected
            assert app.ents[app.query_one("#ents").cursor_row]["id"] == app.selected
            pane = text(app, "#entview")               # and the pane shows it as it is now, both records
            assert "crm:C-1" in pane and "billing:O-9" in pane
    asyncio.run(go())


def test_neighbors_open_over_any_tab_and_esc_goes_back(loaded):
    lt = client.Lattice("http://testserver", "crm")
    client.Lattice("http://testserver", "empty").put_ontology({"kinds": {"site": {}}})

    async def go():
        app = LatticeTUI(lt, by="tester", refresh=0, splash=False, namespaces=["crm", "empty"], tab="history")
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            app.selected = None
            await pilot.press("n")
            assert "pick a thing first" in text(app, "#status") and not app.connected
            await pilot.press("g", *"crm:P-1", "enter")
            await settle(app, pilot)
            eid = lt.lookup("crm:P-1")
            assert app.connected and app.focus_id == app.selected == eid and app.focused.id == "nbrs"
            assert eid in text(app, "#nbrside") and not app.query_one("#ent-listing").display
            await pilot.press("tab", "escape")         # to the details and back, then back to where it was opened
            assert app.focused.id == "nbrs"
            await pilot.press("escape")
            assert app.query_one("#tabs").active == "history" and app.focused.id == "decs" and not app.connected
            await pilot.press("2", "n")
            await settle(app, pilot)
            assert app.connected and app.focused.id == "nbrs"
            await pilot.press("v")
            assert app.focused.id == "around"
            await pilot.press("2")                     # the tab's own key again: its list
            assert app.focused.id == "ents" and app.query_one("#ent-listing").display
            await pilot.press("n")
            await settle(app, pilot)
            assert app.focused.id == "around"          # drawn, as it was left
            await pilot.click("#--content-tab-things") # a tap on the open tab does the same
            await settle(app, pilot)
            assert app.focused.id == "ents" and not app.connected
            await pilot.press("n")
            await settle(app, pilot)
            await pilot.click("#--content-tab-tree")   # and on another only opens that one
            await settle(app, pilot)
            assert app.focused.id == "htree" and app.connected
            await pilot.press("N", "down", "enter")                     # another namespace: its list, with nothing of the first
            await settle(app, pilot)
            assert app.lt.ns != "crm" and not app.connected and app.focus_id is None and eid not in text(app, "#nbrside")
    asyncio.run(go())


@pytest.mark.parametrize(("old", "tab", "main"), [("entities", "things", "ents"), ("neighbors", "things", "ents"),
                                                  ("queue", "review", "qtable"), ("issues", "review", "issues-scroll")])
def test_an_old_tab_opens_the_one_that_has_its_rows_now(loaded, old, tab, main):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt, tab=old)
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            assert app.query_one("#tabs").active == tab and app.focused.id == main
    asyncio.run(go())


def test_review_says_how_many_issues_there_are_and_shows_them(loaded):
    lt = client.Lattice("http://testserver", "crm")
    lt.put_relations("hr", [{"type": "works_at", "from": "crm:P-1", "to": "crm:missing"}])

    async def go():
        app = console(lt, tab="review")
        async with app.run_test(size=(48, 34)) as pilot:
            await settle(app, pilot)
            head = app.query_one("#qhead").content.renderables
            assert "1 issue: i shows it" in [str(x) for x in head]
            await pilot.press("i")
            assert app.focused.id == "issues-scroll" and "relation end not found" in text(app, "#issues-panel")
            await pilot.press("s")                     # answers nothing: no pair is on screen
            await settle(app, pilot)
            assert not lt.decisions()
            await pilot.press("escape")
            assert app.focused.id == "qtable"
            await pilot.click("#qhead")                # a tap does what i does
            assert app.focused.id == "issues-scroll"
    asyncio.run(go())


def test_entities_search_set_and_split(loaded):
    lt = client.Lattice("http://testserver", "crm")
    ana = lt.lookup("crm:P-1")

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 44)) as pilot:
            await settle(app, pilot)
            await pilot.press("2")
            assert len(app.ents) == 3
            await pilot.press("slash", *"trujillo", "enter")      # search by name
            await settle(app, pilot)
            assert [e["id"] for e in app.ents] == [ana] and app.selected == ana
            for field, v in (("title", "Lead"), ("rank", "3")):    # set values by hand, on the thing's own screen
                await pilot.press("e")
                await settle(app, pilot)
                app.screen.query_one("#edit-rows").highlighted = next(i for i, r in enumerate(app.screen.rows) if r.what == "new value" or r[:2] == ("value", field))
                await pilot.press("enter")
                await settle(app, pilot)
                if field == "rank":
                    await pilot.press(*field, "enter")
                    await settle(app, pilot)
                await pilot.press(*v, "enter")
                await settle(app, pilot)
                await pilot.press("escape")
                await settle(app, pilot)
            e = lt.entity(ana)
            assert e["attributes"]["title"] == "Lead" and e["attributes"]["rank"] == 3
            assert e["overrides"]["title"]["by"] == "tester"
            for _ in range(2):                                     # and take both back
                await pilot.press("u")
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

            await pilot.press("6")                                 # History: take the split back
            await settle(app, pilot)
            await pilot.press("up", "up")                          # the highlight stayed where it was, two changes down
            assert app.decs[0]["id"] == d["id"] and [x["undone_by"] for x in app.decs[1:]] == ["tester", "tester"]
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
            await pilot.press("2", "c")
            await settle(app, pilot)
            assert {e["id"] for e in app.ents} == {lt.lookup("crm:C-1"), lt.lookup("crm:P-1")}
            assert all(e["records"] > 1 and e["conflicts"] for e in app.ents)
            assert "Right join?" in text(app, "#entview")
            lt.put_records("crm", [{"key": "P-2", "kind": "person", "name": "Solo"}])
            await pilot.press("c")
            await settle(app, pilot)
            assert not app.conflicts_only and "Solo" in {e["name"] for e in app.ents}
    asyncio.run(go())


def test_an_error_from_the_namespace_before_is_dropped(loaded, monkeypatch):
    lt = client.Lattice("http://testserver", "crm")
    client.Lattice("http://testserver", "other").put_records("x", [{"key": "1", "name": "Only one"}])
    asked, answers = threading.Event(), threading.Event()

    async def go():
        app = LatticeTUI(lt, by="tester", refresh=0, splash=False, namespaces=["crm", "other"])
        async with app.run_test(size=(140, 44)) as pilot:
            await settle(app, pilot)
            service, queue = lt.service, lt.queue

            def slow(real):
                def ask(**kw):
                    if lt.ns == "crm":                         # asked before the switch, and fails after it
                        asked.set()
                        answers.wait(10)
                        raise OSError("too late")
                    return real(**kw)
                return ask

            monkeypatch.setattr(lt, "service", slow(service))
            monkeypatch.setattr(lt, "queue", slow(queue))
            await pilot.press("r")
            while not asked.is_set():
                await pilot.pause(0.05)
            await pilot.press("N", "down", "enter")
            await pilot.pause(0.3)
            answers.set()
            await settle(app, pilot)
            assert lt.ns == "other" and "too late" not in text(app, "#status")
    asyncio.run(go())


def test_a_server_that_hangs_is_said_though_a_refresh_replaced_the_read(loaded, monkeypatch):
    lt = client.Lattice("http://testserver", "crm")
    asks, gives_up, over = [], threading.Event(), threading.Event()

    async def go():
        app = console(lt)
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(app, pilot)

            def hangs():
                asks.append(1)
                (gives_up if len(asks) == 1 else over).wait(10)     # the second is still hanging when the first gives up
                raise OSError("timed out")

            monkeypatch.setattr(lt, "service", hangs)
            app.load_home()
            await pilot.pause(0.2)
            app.load_home()                                    # the next refresh, before the first gave up
            await pilot.pause(0.2)
            gives_up.set()
            await pilot.pause(0.5)
            said = text(app, "#status")
            over.set()
            await settle(app, pilot)
            assert len(asks) == 2 and "timed out" in said
    asyncio.run(go())


def test_a_late_error_doesnt_hide_a_newer_answer(loaded, monkeypatch):
    lt = client.Lattice("http://testserver", "crm")
    asks, gives_up = [], threading.Event()

    async def go():
        app = console(lt)
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(app, pilot)
            queue = lt.queue

            def slow_once(**kw):
                asks.append(1)
                if len(asks) == 1:
                    gives_up.wait(10)
                    raise OSError("timed out")
                return queue(**kw)

            monkeypatch.setattr(lt, "queue", slow_once)
            app.load_queue()
            await pilot.pause(0.2)
            app.load_queue()
            await pilot.pause(0.5)
            gives_up.set()
            await settle(app, pilot)
            assert len(asks) == 2 and not app.failed and "timed out" not in text(app, "#status")
    asyncio.run(go())


def test_home_reads_again_by_itself(loaded):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = LatticeTUI(lt, by="tester", refresh=0.5, splash=False, namespaces=["crm"])
        async with app.run_test(size=(120, 40)) as pilot:
            for _ in range(100):        # not settle: Home reads every half second here, so it may never be quiet
                await pilot.pause(0.05)
                if app.needs:
                    break
            was = [says.plain for _, says in app.needs]
            assert was == ["1 suggestion to settle in crm"]
            lt.put_relations("hr", [{"type": "works_at", "from": "crm:P-1", "to": "crm:missing"}])
            for _ in range(60):
                await pilot.pause(0.1)
                if [says.plain for _, says in app.needs] != was:
                    break
            assert "1 issue in crm" in [says.plain for _, says in app.needs]
    asyncio.run(go())


def test_history_stays_on_its_decision_when_a_new_one_comes(loaded):
    lt = client.Lattice("http://testserver", "crm")
    lt.put_records("yard", [{"key": str(i), "name": f"Shed {i}"} for i in range(4)])
    lt.decide("yard:0", "yard:1", False, by="ada")
    lt.decide("yard:0", "yard:2", False, by="ada")

    async def go():
        app = console(lt)
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(app, pilot)
            await pilot.press("6", "down")
            await settle(app, pilot)
            table = app.query_one("#decs")
            was = app.decs[table.cursor_row]["id"]
            lt.decide("yard:0", "yard:3", False, by="ben")
            app._refresh_quietly()
            await settle(app, pilot)
            assert len(app.decs) == 3 and app.decs[table.cursor_row]["id"] == was and table.cursor_row == 2
    asyncio.run(go())


def test_a_refresh_lets_a_slow_read_finish(loaded, monkeypatch):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt)
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(app, pilot)
            service, answers, asks = lt.service, threading.Event(), []

            def slow():
                asks.append(1)
                answers.wait(10)
                return service()

            monkeypatch.setattr(lt, "service", slow)
            for _ in range(3):
                app._refresh_quietly()
                await pilot.pause(0.1)
            answers.set()
            await settle(app, pilot)
            assert len(asks) == 1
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
            await pilot.press("4", "i")
            await settle(app, pilot)
            assert "relation end not found" in text(app, "#issues-panel")
            await pilot.press("N", "down", "enter")                                 # the next namespace
            await settle(app, pilot)
            assert lt.ns == "other" and [e["name"] for e in app.ents] == ["Only one"]
            assert "No issues" in text(app, "#issues-panel")
    asyncio.run(go())


@pytest.mark.parametrize("width", [48, 140])
def test_another_namespace_is_picked_with_the_key_or_a_tap_on_its_name(loaded, width):
    """the line at the top says how, and a phone, which has no N, has the name to tap there and on the status line (#142)"""
    lt = client.Lattice("http://testserver", "crm")
    for name in ("field", "other"):
        client.Lattice("http://testserver", name).put_records("x", [{"key": "1", "name": f"Only one in {name}"}])

    async def go():
        app = console(lt)                          # it learns of the others when Home is read
        async with app.run_test(size=(width, 34)) as pilot:
            await settle(app, pilot)
            assert "N  Namespace  crm ▾" in str(app.query_one("#home > .choices").render()) and app.active_bindings["N"].enabled
            await pilot.press("N", "down", "down", "enter")        # crm, field, other
            await settle(app, pilot)
            assert lt.ns == "other" and [e["name"] for e in app.ents] == ["Only one in other"]
            assert text(app, "#status").startswith("other ▾")
            await pilot.click("#status", offset=(3, 0))
            await pilot.pause()
            listed = app.screen.query_one("OptionList")
            assert [o.id for o in listed.options] == ["crm", "field", "other"] and listed.highlighted == 2
            assert "1 entities" not in str(listed.options[1].prompt) and "1 entity" in str(listed.options[1].prompt)
            await pilot.click("OptionList", offset=(4, 1))
            await settle(app, pilot)
            assert lt.ns == "field" and [e["name"] for e in app.ents] == ["Only one in field"]
            await pilot.press("N", "escape")                       # and staying changes nothing
            await settle(app, pilot)
            assert lt.ns == "field" and len(app.screen_stack) == 1 and app.active_bindings["N"].enabled
    asyncio.run(go())


def test_one_namespace_has_no_other_to_pick(loaded):
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt)
        async with app.run_test(size=(140, 34)) as pilot:
            await settle(app, pilot)
            await pilot.press("N")
            await pilot.click("#status", offset=(3, 0))
            await pilot.pause()
            assert len(app.screen_stack) == 1 and "N" not in app.active_bindings and "▾" not in text(app, "#status")
    asyncio.run(go())


@pytest.mark.parametrize("width", [48, 140])
def test_every_tab_fits_a_phone_and_a_desk(loaded, width):
    """no main list or page is wider than the screen, and each tab opens"""
    lt = client.Lattice("http://testserver", "crm")

    async def go():
        app = console(lt, tab="review")
        async with app.run_test(size=(width, 34)) as pilot:
            await settle(app, pilot)
            assert app.query_one("#tabs").active == "review" and app.focused.id == "qtable"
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
        app = console(lt, tab="review")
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
            await pilot.press("4")          # the console's own keys work again
            assert app.query_one("#tabs").active == "review"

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
            await pilot.press("2")
            await settle(app, pilot)
            app.query_one("#ents").move_cursor(row=[e["id"] for e in app.ents].index(pine))
            await settle(app, pilot)
            await pilot.press("x", "1", "enter")
            await settle(app, pilot)
            assert lt.lookup("b:1") == lt.lookup("c:1") != lt.lookup("a:1")
            await pilot.press("6")
            await settle(app, pilot)
            row = [str(c) for c in app.query_one("#decs").get_row_at(0)]
            assert app.query_one("#decs").row_count == 1 and row[1:4] == ["split off", "a:1", "b:1 and 1 more"]
            await pilot.press("z", "y")
            await settle(app, pilot)
            assert not lt.decisions() and lt.lookup("a:1") == lt.lookup("b:1") == lt.lookup("c:1")
    asyncio.run(go())
