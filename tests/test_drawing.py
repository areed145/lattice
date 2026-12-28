"""The console's drawings: a hierarchy as a map."""
import asyncio
import re

import pytest

pytest.importorskip("textual")

from test_tui import settle, text

from lattice import client
from lattice import drawing as D
from lattice.console import INK
from lattice.ontology import validate
from lattice.tui import AroundView, LatticeTUI, MapView

NETWORK = {"kinds": {"gear": {}, "server": {}, "guest": {}, "phone": {}},
           "hierarchies": {"network": {"label": "Network", "relations": ["connects_to", "runs_on"], "single_parent": False,
                                       "where": {"by": ["ethernet", "wi-fi", "host"]}},
                           "every": {"relations": ["connects_to", "runs_on"], "single_parent": False}}}


def node(name, *kids, total=None, **kw):
    n = {"id": name, "name": name, "kind": "k", **kw}
    return n if n.get("seen") else {**n, "children": list(kids), "children_total": len(kids) if total is None else total}


def house():
    return node("modem", node("switch", node("ap", node("tv"), node("phone")), node("server", node("web"), node("db"), node("mail"))))


def style_at(d, word):
    """the style a word is drawn in"""
    at = d.text.plain.index(word)
    return " ".join(str(s.style) for s in d.text.spans if s.start <= at < s.end)


def test_a_map_draws_what_is_above_and_below():
    d = D.map_wide(house(), "server")
    rows = d.text.plain.split("\n")
    line = next(r for r in rows if "■ server" in r)
    assert re.search(r"[├└]─ │ ■ server │─+┼─ ■ db", line)
    assert "│ ■ modem │──── │ ■ switch │" in next(r for r in rows if "modem" in r)
    assert D.ABOVE in style_at(d, "│ ■ server") and D.BELOW in style_at(d, "web") and INK in style_at(d, "tv")
    assert [s.id for s in d.spots if s.col == d.spot("ap").col] == ["ap", "server"]
    s = d.spot("server")
    assert d.at(s.col + 3, s.row) == d.at(s.col, s.row + 1) == "server" and d.at(s.col, s.row + 9) is None
    assert D.map_caption(house(), "server", {"phone": {"outside": 3, "total": 4}}).plain == (
        "━ above it  modem › switch\n━ below it  3  web, db, mail\nNot in this hierarchy: 3 of 4 phones")
    assert "at the top" in D.map_caption(house(), "modem").plain and "nothing below it" in D.map_caption(house(), "tv").plain


def test_a_narrow_map_is_a_list_with_a_row_for_each_thing():
    d = D.map_narrow(house(), "ap")
    assert d.text.plain.split("\n") == [
        "■ modem", "└─ ■ switch", "   ├─ ■ ap", "   │  ├─ ■ tv", "   │  └─ ■ phone", "   └─ ■ server", "      ├─ ■ web",
        "      ├─ ■ db", "      └─ ■ mail"]
    assert [d.at(0, i) for i in (0, 5, 8)] == ["modem", "server", "mail"] and d.spot("server").row == 5


@pytest.mark.parametrize("draw", [D.map_wide, D.map_narrow])
def test_a_big_map_counts_what_it_does_not_draw(draw):
    top = node("top", *[node(f"b{i}", *[node(f"b{i}-{j}") for j in range(30)]) for i in range(20)])
    d = draw(top, "b7")
    out = d.text.plain
    assert len(out.split("\n")) < 150 and "■ b7-29" in out                      # the selected thing's are all there
    assert "… 8 more" in out and "▸ 30" in out and "■ b7" in out                # 12 of the 20, the rest counted
    assert "■ b19-0" not in out
    assert "■ b19-3" in draw(top, "b19-3").text.plain                            # the way to the selected one is always drawn


@pytest.mark.parametrize("draw", [D.map_wide, D.map_narrow])
def test_a_second_parent_and_a_cycle(draw):
    top = node("top", node("a", node("x", node("y", node("a", seen=True)))), node("b", node("x", seen=True)))
    out = draw(top, "x")
    assert out.text.plain.count("■ x") == 2 and "■ x ↻" in out.text.plain
    assert D.above(top, "x") == {"a", "b", "top", "y"} and D.below(top, "b") == {"x", "y", "a"}
    assert "and also under b" in D.map_caption(top, "x").plain


def test_a_wide_letter_keeps_the_box_square():
    d = D.map_wide(node("🏠 lake", node("tv")), "🏠 lake")
    from rich.cells import cell_len
    assert {cell_len(r.rstrip()) for r in d.text.plain.split("\n")[::2]} == {d.spots[0].width}


def wired(lt):
    lt.put_ontology(NETWORK)
    kinds = {"modem": "gear", "switch": "gear", "nas": "server", "host": "server", "web": "guest", "db": "guest",
             "adam": "phone", "ana": "phone", "cloud": "gear"}
    links = [("switch", "modem", "ethernet"), ("nas", "switch", "ethernet"), ("host", "switch", "ethernet"),
             ("adam", "switch", "wi-fi"), ("host", "nas", "backups"), ("nas", "cloud", "backups")]
    rels = [{"type": "connects_to", "from": f"net:{a}", "to": f"net:{b}", "key": f"{a}|{b}|{by}", "attributes": {"by": by}}
            for a, b, by in links]
    rels += [{"type": "runs_on", "from": f"net:{g}", "to": "net:host", "attributes": {"by": "host"}} for g in ("web", "db")]
    lt.put_records("net", [{"key": k, "kind": v, "name": k} for k, v in kinds.items()])
    lt.put_relations("net", rels)
    return lt


@pytest.fixture
def lt(loaded):
    return wired(client.Lattice("http://testserver", "home"))


def names(n):
    return {n["name"]: [names(k) for k in n["children"]] if n.get("children") else n["children_total"]}


def test_where_keeps_only_the_links_that_count(lt):
    (top,) = lt.tree(hierarchy="network", depth=9)["roots"]
    assert names(top) == {"modem": [{"switch": [{"adam": 0}, {"host": [{"db": 0}, {"web": 0}]}, {"nas": 0}]}]}
    assert {r["name"] for r in lt.tree(hierarchy="every")["roots"]} == {"modem", "cloud"}
    assert [n["name"] for n in lt.path("net:host", hierarchy="network")["paths"][0]] == ["modem", "switch", "host"]
    assert len(lt.path("net:host", hierarchy="every")["paths"]) > 1
    h = next(h for h in lt.hierarchies() if h["name"] == "network")
    assert (h["nodes"], h["edges"], h["roots"]) == (7, 6, 1) and h["where"] == NETWORK["hierarchies"]["network"]["where"]
    assert h["outside"] == {"gear": {"outside": 1, "total": 3}, "phone": {"outside": 1, "total": 2}}


def test_where_validates():
    def errs(where):
        return " ".join(validate({"hierarchies": {"h": {"relations": ["r"], "where": where}}}))
    assert errs({"by": ["wi-fi", 2, True]}) == ""
    assert "where: a mapping" in errs(["wi-fi"]) and "where.by" in errs({"by": "wi-fi"}) and "where.by" in errs({"by": []})
    assert "double quote" in errs({'b"y': ["x"]})


def test_a_required_parent_is_one_that_counts(lt):
    o = {**NETWORK, "hierarchies": {"network": {**NETWORK["hierarchies"]["network"], "where": {"by": ["wi-fi"]},
                                                "kinds": {"server": {"required": True}}}}}
    lt.put_ontology(o)
    assert {p["name"] for p in lt.hierarchy_check("network")["problems"]} == {"host", "nas"}


def test_a_tree_of_at_most_so_many_things(lt):
    (top,) = lt.tree(hierarchy="network", depth=9, nodes=5)["roots"]
    assert names(top) == {"modem": [{"switch": [{"adam": 0}, {"host": 2}, {"nas": 0}]}]}


def drive(lt, size, go, **kw):
    async def run():
        app = LatticeTUI(lt, by="t", refresh=0, splash=False, namespaces=[lt.ns], tab="tree", **kw)
        async with app.run_test(size=size) as pilot:
            await settle(app, pilot)

            async def press(*keys):
                for k in keys:
                    if k == "neighbors":                            # of the thing already loaded, as n and g open them
                        app.open_neighbors()
                    else:
                        await pilot.press(k)
                    await settle(app, pilot)
            await go(app, pilot, press)
    asyncio.run(run())


def test_the_tree_tab_draws_a_map(lt):
    ids = {n: lt.lookup(f"net:{n}") for n in ("modem", "switch", "host", "adam", "db", "nas")}

    async def go(app, pilot, press):
        m = app.query_one(MapView)
        await press("v")
        assert app.focused is m and m.chosen == app.selected == ids["modem"] and "■ web" in m.plain
        assert "1 of 2 phones" in text(app, "#map-caption")
        await press("right", "right", "down")
        assert m.chosen == app.selected == ids["host"]
        assert "modem › switch" in text(app, "#map-caption") and "db, web" in text(app, "#map-caption")
        await press("right")
        assert m.chosen == ids["db"]
        await press("left", "left")
        assert m.chosen == ids["switch"]
        s = m.drawing.spot(ids["nas"])
        await pilot.click("#map .drawing", offset=(s.col + 1, s.row))
        await settle(app, pilot)
        assert m.chosen == app.selected == ids["nas"]
        await press("h")                                            # the other hierarchy, the same thing
        assert app.hier == "every" and m.chosen == ids["nas"] and "cloud 1 of 2" in text(app, "#map-head")
        await press("t")
        assert m.chosen == m.top["id"] == ids["modem"]
        await press("6", "3")
        assert app.focused is m                                     # the tab comes back to its map
        await press("v")
        assert app.focused is app.query_one("#htree") and app.query_one("#listing").display
    drive(lt, (140, 44), go)


def test_the_map_on_a_phone(lt):
    async def go(app, pilot, press):
        await press("v", "down", "down")
        m = app.query_one(MapView)
        assert m.plain.startswith("■ modem\n└─ ■ switch") and m.chosen == lt.lookup("net:adam")
    drive(lt, (48, 40), go)


def test_a_map_of_a_tree_too_big_to_read_whole(lt, monkeypatch):
    """a thing below what the map read is drawn on the way it sits at, and one left closed opens when picked"""
    monkeypatch.setattr("lattice.tui.MAP_THINGS", 4)

    async def go(app, pilot, press):
        m = app.query_one(MapView)
        await press("v")
        assert "■ switch ▸ 3" in m.plain and "host" not in m.plain
        await press("right")
        assert "■ host" in m.plain and m.chosen == lt.lookup("net:switch")
        await press("right", "down")
        assert m.chosen == lt.lookup("net:host") and "■ web" in m.plain and "■ modem" in m.plain
        assert "modem › switch" in text(app, "#map-caption")
    drive(lt, (140, 44), go)


def test_a_map_of_nothing(loaded):
    lt = client.Lattice("http://testserver", "bare")
    lt.put_ontology({"hierarchies": {"places": {"relations": ["in"]}}})

    async def go(app, pilot, press):
        await press("v", "down", "right", "left", "t", "h", "v", "v")
        assert "Nothing in this hierarchy yet" in text(app, "#map-caption")
    drive(lt, (100, 30), go)


def test_names_that_are_not_plain_letters():
    from rich.cells import cell_len
    for name in ("👨‍👩‍👧 family", "❤️ lamp", "two\nlines"):
        d = D.map_wide({**node("x", node("tv")), "name": name}, "x")
        rows = d.text.plain.split("\n")
        assert len(rows) == 3 and {cell_len(r) for r in (rows[0], rows[2])} == {d.spots[0].width}
        assert cell_len(rows[1].split("──")[0]) == d.spots[0].width


def chain(lt, links, hierarchies=None):
    lt.put_ontology({"hierarchies": hierarchies or {"net": {"relations": ["to"], "single_parent": False}}})
    lt.put_records("net", [{"key": k, "kind": "k", "name": k} for k in sorted({x for ab in links for x in ab})])
    lt.put_relations("net", [{"type": "to", "from": f"net:{a}", "to": f"net:{b}"} for a, b in links])
    return lt


def test_a_deep_map_with_a_cycle_above_it(loaded):
    """the way to a thing past what the map read can come back on itself: it is drawn once, not forever"""
    links = [("a", "t"), ("b", "a"), ("a", "b"), ("c01", "b")] + [(f"c{i + 1:02}", f"c{i:02}") for i in range(1, 15)]
    lt = chain(client.Lattice("http://testserver", "deep"), links + [("c15", "side"), ("side", "c04"), ("z", "c04"), ("b", "c14")])

    async def go(app, pilot, press):
        m = app.query_one(MapView)
        await press("v")
        for name in ("c10", "c15"):
            app.load_map(lt.lookup(f"net:{name}"))
            await settle(app, pilot)
            assert m.chosen == lt.lookup(f"net:{name}") and f"■ {name}" in m.plain and "■ t" in m.plain
        app.load_map(lt.lookup("net:c14"))
        await settle(app, pilot)
        assert "■ z" in m.plain and "■ b ↻" in m.plain          # c04's others are there, and what leads back up is marked
    drive(lt, (180, 44), go)


def test_the_map_closes_when_there_is_nothing_to_draw(lt):
    client.Lattice("http://testserver", "empty").put_ontology({"kinds": {"site": {}}})

    async def go(app, pilot, press):
        app.namespaces = ["home", "empty"]
        await press("v", "N", "down", "enter")
        assert not app.mapping and app.focused is app.query_one("#htree") and "404" not in text(app, "#status")
        assert "No hierarchies" in text(app, "#treeside") and "modem" not in text(app, "#map-caption")
        await press("v")
        assert not app.mapping
    drive(lt, (140, 44), go)


def test_a_pick_made_while_the_map_loads_stays(lt):
    async def go(app, pilot, press):
        m = app.query_one(MapView)
        await press("v")
        before = m.chosen
        app.load_map(before)                                    # a refresh, answered after the pick
        m.pick(lt.lookup("net:host"))
        await settle(app, pilot)
        assert m.chosen == app.selected == lt.lookup("net:host") != before
    drive(lt, (140, 44), go)


def test_a_thing_only_under_a_cut_cycle_is_still_drawn():
    """k0 leads back to k2, which it hangs under: what only that copy of k2 held is drawn under the real one"""
    k2 = node("k2", node("k3"), node("k4"))
    top = D.hang([k2, node("k3", node("k0"))], node("k0", node("k2", node("k3", seen=True), node("k4"))))
    assert D.map_wide(top, "k0").spot("k4") and D.map_wide(top, "k0").text.plain.count("■ k2 ↻") == 1


def near(me, *rels):
    """a neighbors answer: rels are (from, type, to[, valid_from])"""
    ids = sorted({me} | {x for r in rels for x in (r[0], r[2])})
    return {"root": me, "entities": [{"id": i, "name": i, "kind": "k"} for i in ids],
            "relations": [{"from_entity": r[0], "type": r[1], "to_entity": r[2], "valid_from": (r + (None,))[3]} for r in rels]}


def test_one_thing_and_what_it_connects_to():
    res = near("nuc", ("web", "runs_on", "nuc"), ("db", "runs_on", "nuc"), ("nuc", "located_in", "rack", "2024-01"),
               ("nuc", "connects_to", "switch"), ("nuc", "connects_to", "nuc"), ("web", "runs_on", "nuc"))
    d = D.around_wide(res, "nuc")
    out = d.text.plain
    assert out.count("■ nuc") == 1 and out.count("■ rack") == 1 and "web  ■" in out and "2024-01" in out
    side = {s.id: s.col < d.spot("nuc").col for s in d.spots if s.id != "nuc"}
    assert side == {"web": True, "db": True, "rack": False, "switch": False}
    for word in ("runs_on", "located_in", "connects_to"):
        assert out.count(word) == 1
    assert D.around_narrow(res, "nuc").text.plain.split("\n") == [
        "■ nuc", "├─ → connects_to", "│  └─ ■ switch", "├─ → located_in", "│  └─ ■ rack  2024-01", "└─ ← runs_on", "   ├─ ■ db",
        "   └─ ■ web"]


@pytest.mark.parametrize("draw", [D.around_wide, D.around_narrow])
def test_one_thing_with_nothing_or_too_much_around_it(draw):
    assert "■ alone" in draw(near("alone"), "alone").text.plain
    many = near("hub", ("hub", "in", "room"), *[(f"d{i:02}", "on", "hub") for i in range(40)])
    out = draw(many, "hub").text.plain
    assert "■" in out and "… 28 more" in out and "d11" in out and "d12" not in out
    assert "d39" in draw(near("hub", *[(f"d{i:02}", "on", "hub") for i in range(40)]), "hub").text.plain


def test_the_neighbors_tab_draws_a_thing(lt):
    ids = {n: lt.lookup(f"net:{n}") for n in ("switch", "host", "nas", "web", "db")}

    async def go(app, pilot, press):
        a = app.query_one(AroundView)
        app.load_neighbors(ids["host"])
        await press("neighbors", "v")
        assert app.focused is a and a.chosen == app.selected == ids["host"]
        await press("left")
        assert a.chosen in (ids["web"], ids["db"])
        await press("right", "right")
        assert a.chosen == app.selected and a.chosen in (ids["switch"], ids["nas"]) and "enter goes on" in text(app, "#around-caption")
        picked = a.chosen
        await press("r")                                            # a refresh keeps the pick, and what n, e and x act on
        assert a.chosen == app.selected == picked
        await press("enter")
        assert app.focus_id == a.res["root"] == a.chosen == picked and app.focused is a
        await press("3", "2")                                       # another tab and back: still open
        assert app.focused is a
        await press("v")
        assert app.focused is app.query_one("#nbrs") and app.selected == picked
    drive(lt, (140, 40), go)


def test_a_thing_on_both_sides_does_not_trap_the_keys(lt):
    lt = chain(client.Lattice("http://testserver", "both"), [("a", "m"), ("m", "a"), ("z", "m"), ("m", "b")])

    async def go(app, pilot, press):
        a = app.query_one(AroundView)
        app.load_neighbors(lt.lookup("net:m"))
        await press("neighbors", "v")
        seen = [a.chosen]
        for _ in range(6):
            await press("down")
            seen.append(a.chosen)
        assert {lt.lookup(f"net:{x}") for x in "abmz"} == set(seen)
    drive(lt, (48, 40), go)


def test_asking_for_a_thing_again_picks_it(lt):
    ids = {n: lt.lookup(f"net:{n}") for n in ("host", "nas", "switch")}

    async def go(app, pilot, press):
        a = app.query_one(AroundView)
        app.load_neighbors(ids["host"])
        await press("neighbors", "v", "right", "right")
        assert a.chosen == app.selected != ids["host"]
        app.selected = ids["host"]                                  # as g and n do
        await press("n")
        assert a.chosen == app.selected == ids["host"]
    drive(lt, (140, 40), go)


@pytest.mark.parametrize("drawn", [False, True])
def test_the_keys_act_on_the_thing_last_shown(lt, drawn):
    """visiting a tab changes nothing; n from Entities acts on the row, in the list and on the drawing"""
    async def go(app, pilot, press):
        if drawn:
            app.load_neighbors(lt.lookup("net:host"))
            await press("neighbors", "v", "right", "3", "v", "right")
        ents = app.query_one("#ents")
        await press("2")
        for row in range(1, 5):
            await press("2")
            ents.move_cursor(row=row)
            await settle(app, pilot)
            eid = app.ents[row]["id"]
            await press("3", "neighbors", "2")
            assert app.selected == eid
            await press("n")
            assert app.focus_id == app.selected == eid
    drive(lt, (140, 40), go)


def test_a_refresh_keeps_what_the_keys_act_on(lt):
    """the lists behind the open tab fill again too, and used to take the keys with them"""
    async def go(app, pilot, press):
        app.load_neighbors(lt.lookup("net:host"))
        await press("2")
        ents = app.query_one("#ents")
        for row in range(len(app.ents)):
            ents.move_cursor(row=row)
            await settle(app, pilot)
            eid = app.ents[row]["id"]
            await press("r")
            assert app.selected == eid == app.ents[ents.cursor_row]["id"]
            await press("e")
            assert eid == app.screen.eid
            await press("escape")
    drive(lt, (140, 40), go)


@pytest.mark.parametrize("drawn", [False, True])
def test_the_keys_act_on_the_open_tab_s_own_pick(lt, drawn):
    """coming back to a tab, they act on the thing it shows, not on the one last shown elsewhere"""
    ids = {n: lt.lookup(f"net:{n}") for n in ("modem", "host")}

    async def go(app, pilot, press):
        app.load_neighbors(ids["host"])
        await settle(app, pilot)
        if drawn:
            await press("3", "v", "neighbors", "v")
        await press("2")
        row = next(i for i, e in enumerate(app.ents) if e["id"] not in ids.values())
        app.query_one("#ents").move_cursor(row=row)
        await settle(app, pilot)
        other = app.ents[row]["id"]
        for tab, own in (("3", ids["modem"]), ("2", other), ("neighbors", ids["host"])):
            await press(tab)
            assert app.selected == own
            await press("r")
            assert app.selected == own
            await press("6")                                        # a tab with no things of its own changes nothing
            assert app.selected == own
    drive(lt, (140, 40), go)


def slowly(monkeypatch, lt, seconds=0.1):
    """entity details that take a moment, as over a network: reads overlap"""
    import time
    read = lt.entity

    def entity(eid):
        time.sleep(seconds)
        return read(eid)
    monkeypatch.setattr(lt, "entity", entity)


def test_a_refresh_leaves_every_pane_on_its_own_tab_s_thing(lt, monkeypatch):
    slowly(monkeypatch, lt)
    ids = {n: lt.lookup(f"net:{n}") for n in ("modem", "host")}

    async def go(app, pilot, press):
        app.load_neighbors(ids["host"])
        await press("2")
        row = next(i for i, e in enumerate(app.ents) if e["id"] not in ids.values())
        app.query_one("#ents").move_cursor(row=row)
        await settle(app, pilot)
        lt.set_overrides(app.ents[row]["id"], {"note": "changed"})
        await press("r")
        for pane, eid in (("#entview", app.ents[row]["id"]), ("#treeside", ids["modem"]), ("#nbrside", ids["host"])):
            assert eid in app.query_one(pane).plain
        assert "changed" in app.query_one("#entview").plain
    drive(lt, (140, 60), go)


@pytest.mark.parametrize("tab", ["2", "3", "neighbors"])
def test_a_split_by_number_takes_the_record_shown_beside_it(loaded, monkeypatch, tab):
    lt = client.Lattice("http://testserver", "many")
    lt.put_ontology({"identifiers": {"sn": {"match": "exact", "unique": False}}, "hierarchies": {"places": {"relations": ["in"]}}})
    for source in "abcde":
        lt.put_records(source, [{"key": "1", "kind": "k", "name": "Pump", "identifiers": {"sn": "7"}}])
    lt.put_records("a", [{"key": "1", "kind": "k", "name": "Pump", "identifiers": {"sn": "7"}},
                         {"key": "2", "kind": "k", "name": "Valve"}])
    lt.put_relations("a", [{"type": "in", "from": "a:2", "to": "a:1"}])
    pump = lt.lookup("a:1")
    assert lt.entity(pump)["records"] == 5
    pane = {"2": "#entview", "3": "#treeside", "neighbors": "#nbrside"}[tab]

    async def go(app, pilot, press):
        app.load_neighbors(pump)
        await press(tab)
        if tab == "2":
            app.query_one("#ents").move_cursor(row=[e["id"] for e in app.ents].index(pump))
            await settle(app, pilot)
        for _ in range(2):
            refs = [m["ref"] for m in lt.entity(pump)["members"]]
            assert app.records[pane] == (pump, refs)
            shown = app.query_one(pane).plain
            assert all(r in shown for r in refs) and lt.lookup("a:1") == pump
            await press("x", "2", "enter")
            assert [m["ref"] for m in lt.entity(pump)["members"]] == refs[:1] + refs[2:]
        await press("e", "down", "down", "enter")          # past its name and kind: another value
        await settle(app, pilot)
        await press(*"note", "enter")
        await settle(app, pilot)
        await press(*"new", "enter")
        await settle(app, pilot)
        await press("escape")
        assert "new" in app.query_one(pane).plain
        # a change made elsewhere: the number still means the record on screen, which isn't there any more
        refs = [m["ref"] for m in lt.entity(pump)["members"]]
        lt.decide(refs[1], refs[0], same=False)
        await press("x", "2", "enter")
        assert "not split" in text(app, "#status") and [m["ref"] for m in lt.entity(pump)["members"]] == [refs[0], *refs[2:]]
        await press("1", "x", "1", "enter")
        assert "source:key" in text(app, "#status")
    drive(lt, (140, 60), go)


def test_a_number_is_refused_when_the_records_change_behind_the_dialog(lt):
    async def go(app, pilot, press):
        await press("3")
        eid = app.selected
        await press("x")
        app._show_pane("#treeside", "", eid, ["net:other", "net:modem"])       # a read that was on its way
        await press("1", "enter")
        assert "changed meanwhile" in text(app, "#status") and not lt.decisions()
        await press("x", "²", "enter")                      # a digit, but not a number
        assert "not split" in text(app, "#status")
    drive(lt, (140, 60), go)


def test_a_pane_says_so_when_its_thing_cannot_be_read(lt, monkeypatch):
    async def go(app, pilot, press):
        await press("2")
        first = app.ents[0]["id"]
        assert first in app.query_one("#entview").plain

        def fails(eid):
            raise RuntimeError("no answer")
        monkeypatch.setattr(lt, "entity", fails)
        await press("down")
        pane = app.query_one("#entview").plain
        assert first not in pane and app.selected in pane and "no answer" in pane
    drive(lt, (140, 60), go)


def test_a_thing_is_read_after_a_switch_of_namespace(lt, monkeypatch):
    """its hierarchies can come after its things: the other namespace's have no path for them"""
    import time
    other = client.Lattice("http://testserver", "other")
    other.put_ontology({"hierarchies": {"zone": {"relations": ["in"]}}})
    other.put_records("s", [{"key": "a", "kind": "k", "name": "Alone"}])
    read = lt.hierarchies

    def late():
        time.sleep(0.4)
        return read()
    monkeypatch.setattr(lt, "hierarchies", late)

    async def go(app, pilot, press):
        app.namespaces = ["home", "other"]
        await press("2", "N", "down", "enter")
        assert app.lt.ns == "other"
        assert "Alone" in app.query_one("#entview").plain and "read it" not in app.query_one("#entview").plain
    drive(lt, (140, 60), go)


def test_an_empty_list_s_pane_stays_empty(lt, monkeypatch):
    """details still being read when the list empties don't come back over what it says"""
    slowly(monkeypatch, lt, 0.4)

    async def go(app, pilot, press):
        app.action_tab("things")
        app.show_entity(app.ents[0]["id"], "#entview")
        app._show_entities({"entities": [], "total": 0}, None, None, None)
        await settle(app, pilot)
        assert "Nothing matches" in app.query_one("#entview").plain
    drive(lt, (140, 60), go)


def test_a_pick_that_is_no_longer_drawn_goes_back_to_the_middle(lt):
    hub = chain(client.Lattice("http://testserver", "hub"), [(f"d{i:02}", "hub") for i in range(20)])

    async def go(app, pilot, press):
        a = app.query_one(AroundView)
        app.load_neighbors(hub.lookup("net:hub"))
        await press("neighbors", "v")
        a.pick(hub.lookup("net:d18"))
        hub.put_records("net", [{"key": "room", "kind": "k", "name": "room"}])
        hub.put_relations("net", [{"type": "in_room", "from": "net:hub", "to": "net:room"}])
        await press("r")
        assert a.drawing.spot(a.chosen) and a.chosen == app.selected == hub.lookup("net:hub") and "8 more" in a.plain
    drive(hub, (140, 40), go)


def test_a_drawing_fits_a_window_that_changed_while_it_was_hidden(lt):
    async def go(app, pilot, press):
        a = app.query_one(AroundView)
        app.load_neighbors(lt.lookup("net:host"))
        await press("neighbors", "v")
        assert "▶" in a.plain
        await press("6")
        await pilot.resize_terminal(60, 40)
        await press("2")
        assert "→" in a.plain and "▶" not in a.plain
    drive(lt, (120, 40), go)


def choices(app) -> list[str]:
    """the open tab's line of choices, and it is what the tab shows"""
    line = app.query_one(f"#{app.query_one('#tabs').active} > .choices")
    said = [" ".join(c.plain.split()) for c in app.choices()]
    assert line.display == bool(said) and all(x in " ".join(str(line.render()).split()) for x in said)
    assert line.region.width <= app.size.width and line.region.height <= 5
    return [x for x in said if not x.startswith("N ")]           # other tests leave namespaces behind: that one is in test_tui


@pytest.mark.parametrize("width", [48, 140])
def test_each_tab_says_its_choices_and_their_keys(lt, width):
    """what the keys choose, and what is chosen now, is on the screen, and a tap does the same (#144)"""
    async def tap(app, pilot, words):
        line = app.query_one(f"#{app.query_one('#tabs').active} > .choices")
        rows = str(line.render()).split("\n")
        y = next(i for i, x in enumerate(rows) if words in x)
        await pilot.click(line, offset=(1 + rows[y].index(words) + 1, y))
        await settle(app, pilot)

    async def go(app, pilot, press):
        first, second = (h["label"] for h in app.hiers)
        said = choices(app)
        assert said == [f"h Hierarchy {first} · {second}", "v Show as List · Map", "e Change or retire it", "n What it connects to"]
        await tap(app, pilot, "Map")
        assert app.mapping and app.query_one(MapView).drawing
        await tap(app, pilot, second)
        assert app.hier == app.hiers[1]["name"] and app.mapping
        await tap(app, pilot, "List")
        assert not app.mapping
        await tap(app, pilot, "What it connects to")
        assert app.connected and choices(app) == ["e Change or retire it", "v Show as List · Drawing", "esc Back"]
        await tap(app, pilot, "Drawing")
        assert app.drawn and app.query_one(AroundView).drawing
        await tap(app, pilot, "Back")
        assert not app.connected and app.query_one("#tabs").active == "tree"
        await press("6")
        assert choices(app) == []                                   # nothing else to choose
        await press("v", "h")
        assert app.query_one("#tabs").active == "history"
    drive(lt, (width, 44), go)


def test_v_draws_a_thing_from_the_list_of_things(lt):
    async def go(app, pilot, press):
        await press("2", "down")
        assert choices(app) == ["e Change or retire it", "+ Add a thing", "space Mark it", "m Mark all found", "w What was retired",
                                "n What it connects to", "v Draw it"]
        eid = app.selected
        await press("v")
        a = app.query_one(AroundView)
        assert app.connected and app.focused is a and a.chosen == app.focus_id == eid
        await press("v")
        assert app.focused is app.query_one("#nbrs")
        await press("escape")
        assert app.focused is app.query_one("#ents")
    drive(lt, (140, 44), go)


GRID = {"kinds": {"site": {}, "room": {}, "lamp": {}, "robot": {}},
        "relations": {"in": {"from": ["room", "lamp"], "to": ["site", "room"]}, "near": {}, "feeds": {"from": ["site"], "to": ["lamp"]}},
        "hierarchies": {"place": {"relations": ["in"], "kinds": {"room": {"parents": ["site"]}}}}}      # no room in a room


@pytest.mark.parametrize("width", [48, 140])
def test_the_ontology_tab_says_what_connects_to_what(loaded, width):
    """counts, what is allowed and unused, and what isn't allowed; the next namespace has its own (#145)"""
    from lattice import console as C
    lt = client.Lattice("http://testserver", "grid")
    lt.put_ontology(GRID)
    lt.put_records("s", [{"key": k, "kind": kind, "name": k} for k, kind in (("s", "site"), ("a", "room"), ("b", "room"), ("l", "lamp"))])
    lt.put_relations("s", [{"type": t, "from": f"s:{a}", "to": f"s:{b}"} for t, a, b in
                           (("in", "a", "s"), ("in", "b", "s"), ("in", "l", "a"), ("feeds", "a", "l"))])
    rep = lt.ontology_report()
    con = C.connections(rep["ontology"], rep)
    assert con["rows"] == [("site", 1), ("room", 2), ("lamp", 1), ("robot", 0)] and con["cols"] == ["site", "room", "lamp"]
    assert con["cells"] == {("room", "site"): [("in", 2, True)], ("lamp", "site"): [("in", 0, True)],
                            ("lamp", "room"): [("in", 1, True)], ("site", "lamp"): [("feeds", 0, True)],
                            ("room", "lamp"): [("feeds", 1, False)]} and con["open"] == ["near"]

    async def go(app, pilot, press):
        await press("5")
        assert choices(app) == ["v Show as Description · What connects to what"]
        await press("v")
        words = text(app, "#links-words")
        assert "amber none" in words and "Red" in words and "near" in words
        if width == 48:
            assert app.focused.id == "links-scroll" and "feeds 1 → ■ lamp" in text(app, "#links-list")
        else:
            t = app.query_one("#links")
            assert app.focused is t and [str(x) for x in t.get_row_at(1)] == ["■ room  2", "in  2", "·", "feeds  1"]
        await press("6", "5")
        assert app.query_one("#grid").display and not app.query_one("#onto-scroll").display
        app.show_namespace("home")
        await settle(app, pilot)
        assert "feeds" not in str(app.con)
        await press("v")
        assert app.focused.id == "onto-scroll"
    client.Lattice("http://testserver", "home").put_ontology({"kinds": {"site": {}}})
    drive(lt, (width, 44), go)
