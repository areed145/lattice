"""The terminal UI, driven by keys through Textual's test pilot against an in-process Lattice."""
import asyncio

import pytest

pytest.importorskip("textual")

from lattice import client  # noqa: E402
from lattice.tui import LatticeTUI, parse_filter  # noqa: E402


def test_parse_filter():
    assert parse_filter("kind=tag band=high min=0.8 sort=impact id=desc") == {
        "kind": "tag", "band": "high", "min_score": 0.8, "sort": "impact", "identifier": "desc"}
    assert parse_filter("organization") == {"kind": "organization"}
    with pytest.raises(ValueError):
        parse_filter("colour=red")


async def settle(app, pilot):
    for _ in range(40):
        await pilot.pause(0.05)
        if not any(w.is_running for w in app.workers):
            return


def test_review_with_single_keys(loaded):
    lt = client.Lattice("http://testserver", "crm")
    assert lt.queue()["open"] == 1

    async def go():
        app = LatticeTUI(lt, by="tester")
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(app, pilot)
            assert len(app.items) == 1
            await pilot.press("s")                     # same thing
            await settle(app, pilot)
            assert lt.queue()["open"] == 0 and app.undo_stack
            d = lt.decisions()[-1]
            assert d["same"] and d["by"] == "tester" and d["why"] == "lattice tui"
            await pilot.press("u")                     # undo
            await settle(app, pilot)
            assert lt.queue()["open"] == 1 and not lt.decisions()
            await pilot.press("k")                     # skip: gone from this session's list only
            await settle(app, pilot)
            assert app.items == [] and lt.queue()["open"] == 1
            await pilot.press("3")
            await pilot.press("g")
            await pilot.press(*"crm:P-1", "enter")
            await settle(app, pilot)
            assert app.focus_id == lt.lookup("crm:P-1")
            await pilot.press("4")
            await settle(app, pilot)
    asyncio.run(go())
