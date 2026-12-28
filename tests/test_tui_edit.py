"""The console's screens for changing things by hand, driven by keys and clicks."""
import asyncio
import time

import pytest
import requests

pytest.importorskip("textual")

from test_edits import HOME, house
from test_tui import console, settle, text

from lattice import client


@pytest.fixture
def home(loaded):
    lt = client.Lattice("http://testserver", "home")
    lt.put_ontology({**HOME, "strict": True})
    lt.sync(house())
    return lt


def drive(lt, script, size=(120, 40)):
    async def go():
        app = console(lt, tab="things")
        async with app.run_test(size=size) as pilot:
            await settle(app, pilot)

            async def press(*keys):
                for k in keys:                            # a word is typed at once, a key on its own
                    await pilot.press(*(k if k not in KEYS else [k]))
                    await settle(app, pilot)
            await script(app, pilot, press)
    asyncio.run(go())


KEYS = {"enter", "backspace", "pagedown", "escape", "down", "up", "plus", "space", "slash"}


async def open_thing(app, press, name):
    await press("slash", name, "enter", "e")
    assert app.screen.__class__.__name__ == "EditScreen"


def at(app, what, start=""):
    """put the highlight on a line"""
    rows = app.screen.rows
    app.screen.query_one("#edit-rows").highlighted = next(
        i for i, r in enumerate(rows) if r.what == what and start in r.text.plain)


def lines(app):
    return [r.text.plain for r in app.screen.rows]


def choices(app):
    return [c.row().plain for c in app.screen.shown]


def status(app):
    return str(app.screen.query_one("#edit-status").render())


def keys_line(app):
    if len(app.screen_stack) > 1:
        return app.screen.query_one("#edit-choices")
    return app.query_one(f"#{app.query_one('#tabs').active} > .choices")


async def tap(app, pilot, words):
    """a tap on one of the choices on the line of keys"""
    rows = keys_line(app).render().plain.split("\n")
    y = next(i for i, row in enumerate(rows) if words in row)
    await pilot.click(keys_line(app), offset=(1 + rows[y].index(words), y))
    await settle(app, pilot)


def test_a_value_is_changed_and_goes_back(home):
    async def go(app, pilot, press):
        await open_thing(app, press, "beacon")
        assert any(line.startswith("name") and "eero Beacon" in line and "svc says Beacon" in line for line in lines(app))
        at(app, "value", "model")
        await press("enter", "enter")                     # what is there now, and nothing typed: nothing changes
        assert home.edits()["total"] == 0
        await press("enter", "Beacon 1", "enter")
        assert "model" in status(app) and any("model" in line and "by hand, tester" in line and "ha says Beacon" in line for line in lines(app))
        await press("enter")
        assert choices(app)[0].startswith("back to what the sources say")
        await press("down", "enter")
        assert home.entity(home.lookup("svc:beacon"))["attributes"]["model"] == "Beacon"
        await press("u")
        assert home.entity(home.lookup("svc:beacon"))["attributes"]["model"] == "Beacon 1"
        at(app, "value", "model")
        await press("d")                                  # the same, with one key
        assert home.entity(home.lookup("svc:beacon"))["overrides"] == {}
        await press("d")
        assert "can't be taken away" in status(app)
    drive(home, go)


def test_a_thing_is_moved(home):
    async def go(app, pilot, press):
        await open_thing(app, press, "beacon")
        at(app, "relation", "located_in")
        await press("m")
        assert [c.split()[0] for c in choices(app)] == ["Attic"]          # not where it is, and only what the ontology allows
        await press("attic", "enter")
        assert choices(app)[0].startswith("It moved today") and len(choices(app)) == 2
        await press("enter")
        rels = [r for r in home.entity(home.lookup("svc:beacon"))["relations"] if r["type"] == "located_in"]
        assert {r["to_name"]: (bool(r["valid_from"]), bool(r["valid_to"])) for r in rels} == {"Attic": (True, False), "Guest bedroom": (False, True)}
        paths = home.path(home.lookup("svc:beacon"), hierarchy="place")["paths"]
        assert [p[0]["name"] for p in paths] == ["Attic"]
        await press("u")
        at(app, "new relation")                           # the long way: the console asks what becomes of the old place
        await press("enter")
        assert not any("part_of" in c and c.startswith("→") for c in choices(app))
        await press("located", "enter", "attic", "enter")
        assert len(choices(app)) == 3
        await press("down", "enter")                      # the old one was never so
        assert any("Guest bedroom" in line and "taken away by tester" in line for line in lines(app))
        at(app, "away")
        await press("enter")
        assert any(line.startswith("→ located_in") and "Guest bedroom" in line for line in lines(app))
    drive(home, go)


def test_a_relation_gets_a_date_and_a_detail(home):
    async def go(app, pilot, press):
        await open_thing(app, press, "beacon")
        at(app, "relation", "located_in")
        await press("enter", "enter", "2026-11-02", "enter")
        at(app, "relation", "located_in")
        await press("enter", "down", "down", "enter", "high", "enter")
        r = next(r for r in home.entity(home.lookup("svc:beacon"))["relations"] if r["type"] == "located_in")
        assert (r["valid_from"], r["attributes"]) == ("2026-11-02", {"shelf": "high"}) and r["corrected"]["by"] == "tester"
        assert any("since 2026-11-02" in line and "ha, corrected by tester" in line for line in lines(app))
        await press("enter", "enter", "yesterday", "enter")                # refused: said, and nothing changed
        assert "a date, such as" in status(app)
        await press("d")
        assert len(home.entity(home.lookup("svc:beacon"))["taken_away"]) == 1
    drive(home, go)


def test_the_beacon_is_retired_and_brought_back(home):
    beacon = home.lookup("svc:beacon")

    async def go(app, pilot, press):
        await open_thing(app, press, "beacon")
        await press("t")
        plan = str(app.screen.query_one("#plan").render()) if hasattr(app.screen.query_one("#plan").render(), "plain") else ""
        assert app.screen.__class__.__name__ == "Review" and ("2 parts" in plan or not plan)
        await press("escape")
        assert home.edits()["total"] == 0
        await press("t", "gone from eero", "enter")
        assert len(app.screen_stack) == 1 and "3 other things had a relation with it" in text(app, "#status")
        assert home.lookup("svc:beacon") is None and home.retired()[0]["why"] == "gone from eero"
        home.sync(house())
        await press("w")
        assert any("eero Beacon" in c and "gone from eero" in c and "ha, svc still send it" in c for c in choices(app))
        i = next(i for i, c in enumerate(choices(app)) if c.startswith("eero Beacon"))
        await press(*["down"] * i, "enter")
        assert choices(app)[0].startswith("Bring it back") and any("Guest bedroom" in c for c in choices(app))
        await press("escape", "escape", "slash", "kind=device eave", "enter", "e")      # what was connected to it says so
        assert any("mac=aa:01" in line and "not there now" in line for line in lines(app)), lines(app)
        await press("escape", "w", *["down"] * i, "enter", "enter")
        assert home.lookup("svc:beacon") == beacon and home.retired() == []
        await press("6")
        assert app.decs[0]["undone"] and "taken back" in str(app.query_one("#decs").get_row_at(0)[1])
    drive(home, go)


def test_history_takes_an_edit_back(home):
    home.edit([{"do": "set", "thing": "svc:eero", "fields": {"room": "Hall"}}], by="ana", why="moved")

    async def go(app, pilot, press):
        await press("6")
        row = [str(c) for c in app.query_one("#decs").get_row_at(0)]
        assert row[:3] == ["e1", "edit", "eero Max 7: room nothing → Hall"] and "ana" in row
        await press("z", "n")
        assert home.edits()["edits"][0]["undone"] is None
        await press("z", "y")
        assert home.edits()["edits"][0]["undone_by"] == "tester"
        await press("z")
        assert len(app.screen_stack) == 1 and "taken back already" in text(app, "#status")
    drive(home, go)


def test_many_things_at_once(home):
    async def go(app, pilot, press):
        await press("slash", "kind=device", "enter", "m")
        assert len(app.marks) == 3 and "3 marked" in text(app, "#ehead")
        await press("m")
        assert not app.marks
        await press("space", "space", "e", "enter", "room", "enter", "Hall", "enter")
        assert app.screen.__class__.__name__ == "Review"
        await press("enter")
        assert sum(e["attributes"].get("room") == "Hall" for e in home.entities(kind="device")["entities"]) == 2
        await press("e", "down", "enter", "located", "enter", "attic", "enter")
        assert "1 of them is located_in Guest bedroom now" in str(app.screen.says)
        await press("enter", "enter")
        assert "places" not in text(app, "#status")
        attic = home.lookup("ha:area/attic")
        assert len(home.relations(entity=attic)["relations"]) == 2
        await press("e", "down", "down", "enter", "enter")
        assert not app.marks and home.entities(kind="device")["total"] == 1
        for _ in range(3):
            await press("u")
        assert home.entities(kind="device")["total"] == 3 and home.relations(entity=attic)["relations"] == []
    drive(home, go)


def test_a_new_thing_and_one_that_is_there_already(home):
    async def go(app, pilot, press):
        await press("plus", "device", "enter", "eave")
        assert choices(app)[0].startswith("add eave") and any(c.startswith("Eave lights") for c in choices(app))
        await press("down", "enter")                      # that one was meant
        assert app.screen.eid == home.lookup("ha:device/eave")
        await press("escape", "plus", "device", "enter", "Switch 1", "enter", "mac", "enter", "aa:09", "enter")
        assert home.lookup("mac=AA:09") == app.screen.eid and home.entity(app.screen.eid)["name"] == "Switch 1"
        await press("u")
        assert home.lookup("mac=aa:09") is None and "retired" in status(app)
    drive(home, go)


def test_a_phone_does_it_with_taps(home):
    async def go(app, pilot, press):
        await press("slash", "beacon kind=device", "enter")
        await tap(app, pilot, "Change or retire it")
        ol = app.screen.query_one("#edit-rows")
        assert ol.max_scroll_x == 0
        row = next(i for i, r in enumerate(app.screen.rows) if r.what == "value" and r.key == "model")
        await pilot.click("#edit-rows", offset=(4, 1 + sum(len(ol.get_option_at_index(i).prompt.wrap(app.console, 42)) for i in range(row))))
        await settle(app, pilot)
        assert app.screen.__class__.__name__ == "Pick" and "model" in str(app.screen.says)
        await press("Beacon 1")
        await pilot.click("Pick OptionList", offset=(4, 0))
        await settle(app, pilot)
        assert home.entity(home.lookup("svc:beacon"))["attributes"]["model"] == "Beacon 1"
        await tap(app, pilot, "Undo")
        assert home.entity(home.lookup("svc:beacon"))["attributes"]["model"] == "Beacon"
        await tap(app, pilot, "Relate it to something")
        assert app.screen.__class__.__name__ == "Pick"
        await press("escape")
        await tap(app, pilot, "Back")
        assert len(app.screen_stack) == 1
        await tap(app, pilot, "Add a thing")
        assert "new thing" in str(app.screen.says)
        await press("escape")
        await tap(app, pilot, "m  Mark all found")         # on the key itself, not its words
        await tap(app, pilot, "marked")
        assert any(c.startswith("Set one value") for c in choices(app))
    drive(home, go, size=(48, 40))


@pytest.mark.parametrize("size", [(48, 40), (140, 40)])
def test_the_keys_that_change_things_are_on_the_screen(home, size):
    async def go(app, pilot, press):
        def says():
            return keys_line(app).render().plain.split("\n")
        await press("slash", "beacon kind=device", "enter")
        shown = "   ".join(says())
        for words in ("e  Change or retire it", "+  Add a thing", "space  Mark it", "m  Mark all found", "w  What was retired"):
            assert words in shown
        assert "u  Undo" not in shown and all(len(line) <= size[0] - 2 for line in says())
        await press("m")
        assert "e  Change the 1 marked" in "   ".join(says())
        await press("m", "e")
        lines_ = says()
        for words in ("enter  Change this line", "+  Relate it", "m  Move it", "d  Take this line away", "t  Retire it", "u  Undo", "esc  Back"):
            assert words in "   ".join(lines_)
        quiet = {c.plain.strip().split()[0]: "bold" not in str(c.spans[0].style) for c in app.screen.choices()}
        assert quiet["m"] and quiet["u"] and not quiet["enter"]
        at(app, "relation", "located_in")
        await settle(app, pilot)
        assert says() == lines_ and "bold" in str(app.screen.choices()[2].spans[0].style)      # lit, and nothing moved
        await press("d")
        assert "bold" in str(app.screen.choices()[5].spans[0].style)
        await press("escape", "3")
        assert "e  Change or retire it" in "   ".join(says()) and "u  Undo the last change" in "   ".join(says())
        await press("6")
        assert says()[-1].strip().endswith("z  Take the highlighted one back")
        await press("z", "y")
        assert home.edits()["edits"][0]["undone"] and not app.up.made
    drive(home, go, size=size)


def slow(monkeypatch, lt, name, seconds):
    """a call that takes a while, as over a network"""
    real = getattr(lt, name)

    def later(*a, **kw):
        time.sleep(seconds)
        return real(*a, **kw)
    monkeypatch.setattr(lt, name, later)


def test_a_key_during_a_save_waits_its_turn(home, monkeypatch):
    fan = home.lookup("ha:device/eave")
    home.edit([{"do": "set", "thing": fan, "fields": {"room": "Hall"}}])

    async def go(app, pilot, press):
        app.up.made.append(home.edits()["edits"][0]["id"])
        await open_thing(app, press, "eave")
        slow(monkeypatch, home, "edit", 0.6)
        at(app, "new value")
        await press("enter", "level", "enter")
        await pilot.press("2", "enter")
        await pilot.pause(0.1)
        await pilot.press("u")                            # meant for the change that is on its way
        await pilot.pause(0.1)
        assert "still waiting" in status(app)
        await settle(app, pilot)
        assert home.entity(fan)["overrides"].keys() == {"room", "level"} and len(app.up.made) == 2
        await press("u")
        assert home.entity(fan)["overrides"].keys() == {"room"}

        def lost(edit, by=""):                            # it is done, and the answer never comes
            undo(edit, by=by)
            raise requests.ReadTimeout("timed out")
        at(app, "new value")
        await press("enter", "wall", "enter", "3", "enter")
        undo = home.undo_edit
        with monkeypatch.context() as m:
            m.setattr(home, "undo_edit", lost)
            await press("u")
        assert "may have been taken back or not" in status(app) and not any(line.startswith("wall") for line in lines(app))
        await press("u")                                  # so a person presses it again: only that one, not the one before
        assert "taken back already" in status(app) and home.entity(fan)["overrides"].keys() == {"room"}
        await press("u", "u")
        assert home.entity(fan)["overrides"] == {} and "nothing to undo" in status(app)
    drive(home, go)


def test_a_server_that_is_away_is_said(home, monkeypatch):
    def away(*a, **kw):
        raise requests.ConnectionError("server away")

    async def go(app, pilot, press):
        await open_thing(app, press, "beacon")
        at(app, "relation", "located_in")
        with monkeypatch.context() as m:
            m.setattr(home, "entities", away)
            await press("m", "attic", "enter")
            assert app.screen.__class__.__name__ == "Pick" and not app.screen.shown
            assert "server away" in str(app.screen.query_one("OptionList").get_option_at_index(0).prompt)
            await press("escape")
            m.setattr(home, "edit", away)
            m.setattr(home, "entity", away)
            await press("d")
            assert "may have been saved or not" in status(app) and app.up.made == []
        await press("d")
        assert len(app.up.made) == 1
        await press("escape", "space", "e", "enter", "room", "enter", "Hall", "enter")
        with monkeypatch.context() as m:
            for name in ("edit", "entity", "entities"):
                m.setattr(home, name, away)
            await press("enter")
            assert "may have been saved or not" in text(app, "#status")
    drive(home, go)


def test_enter_never_takes_what_was_not_picked(home, monkeypatch):
    beacon = home.lookup("svc:beacon")
    home.edit([{"do": "set", "thing": "svc:eero", "fields": {"model": "Max7"}},
               {"do": "set", "thing": beacon, "fields": {"tags": ["a", "b"], "lit": True, "room": "Hall "}}])

    async def go(app, pilot, press):
        await open_thing(app, press, "beacon")
        at(app, "value", "model")
        await press("enter", "backspace", "enter")        # cleared: not a wish for the first one listed
        assert app.screen.__class__.__name__ == "Pick" and "Max7" in choices(app)[-1]
        await press("escape")
        at(app, "value", "room")
        await press("enter", "enter")                     # nothing typed: nothing changes, not even a space
        assert home.edits()["total"] == 1
        for field, keys, now in (("tags", ("end", "left", *', "c"'), ["a", "b", "c"]), ("lit", tuple("false"), False)):
            at(app, "value", field)
            await press("enter")
            await pilot.press(*(NAMES.get(k, k) for k in keys), "enter")
            await settle(app, pilot)
            assert home.entity(beacon)["attributes"][field] == now
        slow(monkeypatch, home, "entities", 0.4)
        at(app, "new relation")
        await press("enter", "located")
        await pilot.press("enter")
        await pilot.pause(0.1)
        await pilot.press("enter")                        # the list isn't there yet
        await settle(app, pilot)
        assert app.screen.__class__.__name__ == "Pick" and len(choices(app)) == 2
    drive(home, go)


NAMES = {",": "comma", " ": "space", '"': "quotation_mark"}


def test_long_lists_and_plans_keep_the_buttons_in_sight(home):
    home.put_records("many", [{"key": f"a{i:02}", "kind": "area", "name": f"Area {i:02}"} for i in range(60)] + [
        {"key": f"e{i:02}", "kind": "entity", "name": f"Part {i:02}"} for i in range(60)])
    home.put_relations("many", [{"type": "part_of", "from": f"many:e{i:02}", "to": "svc:eero"} for i in range(60)])

    async def go(app, pilot, press):
        def seen(w):
            return app.screen.region.contains_region(w.region)
        await open_thing(app, press, "eero max")
        await press("plus", "located", "enter", *["down"] * 19)
        ol = app.screen.query_one("OptionList")
        assert seen(ol) and seen(app.screen.query_one(".foot"))
        assert ol.scroll_offset.y <= ol.highlighted < ol.scroll_offset.y + ol.size.height
        await press("escape", "t")
        assert all(seen(app.screen.query_one(w)) for w in ("Input", "#yes", "#no"))
        await press("pagedown")
        assert app.screen.query_one("VerticalScroll").scroll_offset.y == 8
        await pilot.click("#yes")
        await settle(app, pilot)
        assert home.lookup("svc:eero") is None
        await press("6", "z")
        assert seen(app.screen.query_one(".answer"))
        await press("down", "y")
        assert home.lookup("svc:eero")
    drive(home, go, size=(48, 24))


def test_marks_gather_from_searches_and_a_gone_thing_loses_its_mark(home):
    async def go(app, pilot, press):
        await press("slash", "kind=device eave", "enter", "m", "slash", "kind=area", "enter", "m")
        assert len(app.marks) == 3
        await press("m")                                  # only what this search found
        assert len(app.marks) == 1
        await press("slash", "nosuch", "enter", "m")
        assert len(app.marks) == 1 and "nothing here to mark" in text(app, "#status")
        await press("slash", "kind=device", "enter", "m")
        home.edit([{"do": "retire", "thing": "svc:eero"}])
        await press("e", "enter", "room", "enter", "Hall", "enter")
        assert "eero Max 7 is not there any more" in text(app, "#status") and len(app.marks) == 2
    drive(home, go)


def test_a_new_word_comes_after_what_is_there(home):
    home.put_ontology({**HOME, "kinds": {**HOME["kinds"], "site": {"label": "House"}, "hx": {"label": "Heat exchanger"}}})      # not strict

    home.edit([{"do": "set", "thing": "svc:eero", "fields": {"room_id": 1, "room": "Hall"}}, {"do": "set", "thing": "svc:beacon", "fields": {"room_id": 2}}])

    async def go(app, pilot, press):
        await open_thing(app, press, "eave")
        await press("plus", "locat")
        assert choices(app)[0].startswith("→ located_in") and "→ locat " in choices(app)[1]
        await press("escape")
        await press("plus", "feeds", "enter", "attic", "enter")
        assert any(line.startswith("→ feeds") for line in lines(app))
        for typed, first in (("room", "room  on 1"), ("roo", "room_id  on 2"), ("on", "a new one: on"), ("o", "a new one: o")):
            at(app, "new value")                          # a name typed in full is that one, and "on 2" isn't a name
            await press("enter", typed)
            assert choices(app)[0] == first
            await press("escape")
        await press("plus", "device")
        assert choices(app)[0] == "→ device  a new type"
        await press("escape")
        await press("escape")
        for typed, first, n in (("sit", "House  site", 2), ("site", "House  site", 1), ("exch", "Heat exchanger  hx", 2), ("pump", "pump  a new kind", 1)):
            await press("plus", typed)
            assert choices(app)[0] == first and len(choices(app)) == n
            await press("escape")
    drive(home, go)


def test_an_answer_after_the_screen_was_left(home, monkeypatch):
    async def go(app, pilot, press):
        await open_thing(app, press, "beacon")
        slow(monkeypatch, home, "entity", 0.3)
        await press("t", "enter")                         # it closes while its own screen is being read again
        assert len(app.screen_stack) == 1 and "retired eero Beacon" in text(app, "#status")
        await press("slash", "eave", "enter", "e")
        await pilot.press("r", "escape")
        await settle(app, pilot)
        assert len(app.screen_stack) == 1
    drive(home, go)


def test_a_relation_to_many_kinds_finds_them_all(home):
    kinds = [f"k{i}" for i in range(9)]
    home.put_ontology({**HOME, "kinds": {**HOME["kinds"], **{k: {} for k in kinds}}, "relations": {**HOME["relations"], "near": {"to": kinds}}})
    home.put_records("many", [{"key": str(i), "kind": "device", "name": f"Zone {i:04}"} for i in range(1200)] + [{"key": "t", "kind": "k8", "name": "Zone target"}])

    async def go(app, pilot, press):
        await open_thing(app, press, "eave")
        await press("plus", "near", "enter")
        assert choices(app) == ["Zone target  k8  many"]
        await press("zone")
        assert choices(app) == ["Zone target  k8  many"]
        await press("escape", "escape", "slash", "kind=device eave", "enter", "m", "e", "enter", "name", "enter", "true", "enter", "enter")
        assert home.entity(home.lookup("ha:device/eave"))["name"] == "true"
    drive(home, go)


def test_the_picked_line_stays_in_sight_when_a_keyboard_opens(home):
    home.put_records("many", [{"key": f"a{i:02}", "kind": "area", "name": f"Area {i:02}"} for i in range(30)])

    async def go(app, pilot, press):
        await open_thing(app, press, "eave")
        await press("plus", "located", "enter", *["down"] * 12)
        await pilot.resize_terminal(48, 16)
        await settle(app, pilot)
        ol = app.screen.query_one("OptionList")
        assert ol.highlighted == 12 and ol.scroll_offset.y <= 12 < ol.scroll_offset.y + ol.size.height
    drive(home, go, size=(48, 40))
