"""Capture the console screenshots in docs/how-to/maintain.md: a pretend house whose network beacon was taken down.

    python tools/docs_maintain.py

It starts a throwaway Lattice, loads two sources that both know the beacon, and drives the console with keys through
Textual's test pilot. Each screenshot is saved as docs/assets/cli/maintain-<name>.svg. It fails when a step doesn't do
what the page says.
"""
from __future__ import annotations

import asyncio
import tempfile
from typing import Any

from docs_cli import OUT, start, typed

ONTOLOGY = {
    "label": "Home", "strict": True,
    "kinds": {"site": {"label": "House"}, "area": {"label": "Area"}, "device": {"label": "Device"}, "entity": {"label": "HA entity"}},
    "relations": {"part_of": {"from": ["entity"], "to": ["device"], "part": True},
                  "located_in": {"from": ["device", "area"], "to": ["area", "site"]},
                  "connects_to": {"from": ["device"], "to": ["device"]}},
    "identifiers": {"mac": {"normalize": ["lower"]}, "ip": {}},
    "source_priority": ["inventory"],
    "fields": {"name": {"conflicts": False}},
    "hierarchies": {"location": {"label": "Location", "relations": ["located_in"]}, "network": {"label": "Network", "relations": ["connects_to"]}},
}
AREAS = ("Guest bedroom", "Office", "Living room", "Hall closet")
DEVICES = (("eero-max", "eero Max 7", "Hall closet", "eero", "aa:00:01"), ("beacon", "eero Beacon", "Guest bedroom", "eero", "aa:00:02"),
           ("lamp", "Guest lamp", "Guest bedroom", "Lutron", "aa:00:03"), ("fan", "Guest fan", "Guest bedroom", "Bond", "aa:00:04"),
           ("tv", "Living room TV", "Living room", "LG", "aa:00:05"))
PARTS = (("light.beacon_status", "Beacon status light", "beacon"), ("sensor.beacon_round_trip", "Beacon round trip", "beacon"),
         ("light.guest_lamp", "Guest lamp light", "lamp"))


def sources() -> list[dict]:
    def rel(kind: str, a: str, b: str) -> dict:
        return {"type": kind, "from": a, "to": b}
    ha = {"source": "home_assistant", "records": [
        {"key": "house", "kind": "site", "name": "House"},
        *({"key": a, "kind": "area", "name": a} for a in AREAS),
        *({"key": k, "kind": "device", "name": n, "identifiers": {"mac": mac}, "attributes": {"manufacturer": make}} for k, n, _, make, mac in DEVICES),
        *({"key": k, "kind": "entity", "name": n} for k, n, _ in PARTS)],
        "relations": [*(rel("located_in", f"home_assistant:{a}", "home_assistant:house") for a in AREAS),
                      *(rel("located_in", f"home_assistant:{k}", f"home_assistant:{a}") for k, _, a, _, _ in DEVICES),
                      *(rel("part_of", f"home_assistant:{k}", f"home_assistant:{d}") for k, _, d in PARTS)]}
    inventory = {"source": "inventory", "records": [
        {"key": "eero", "kind": "device", "name": "eero gateway", "identifiers": {"mac": "aa:00:01"}},
        {"key": "beacon", "kind": "device", "name": "eero Beacon (guest)", "identifiers": {"mac": "aa:00:02"}, "attributes": {"floor": 1}},
        {"key": "fan", "kind": "device", "name": "Guest room fan", "identifiers": {"mac": "aa:00:04"}}],
        "relations": [rel("connects_to", "inventory:beacon", "inventory:eero"), rel("connects_to", "inventory:fan", "inventory:beacon")]}
    return [ha, inventory]


def drive(lt: Any, steps: list[Any], size: tuple[int, int] = (110, 32)) -> None:
    """steps: a key, a list of keys typed at once, or ("save", name)"""
    from lattice.tui import LatticeTUI

    async def go() -> None:
        app = LatticeTUI(lt, by="alice", refresh=0, splash=False, namespaces=[lt.ns], tab="things")
        async with app.run_test(size=size) as pilot:
            async def settle() -> None:
                quiet = 0
                for _ in range(400):
                    await pilot.pause(0.05)
                    quiet = 0 if app.up.calls or any(not w.is_finished and w.group != "job" for w in app.workers) else quiet + 1
                    if quiet >= 4:
                        return
            await settle()
            for s in steps:
                if isinstance(s, tuple):
                    svg = app.export_screenshot(title=f"lattice  ·  {lt.ns}").replace(lt.url, "http://localhost:8095")
                    (OUT / f"maintain-{s[1]}.svg").write_text(svg)
                    print(f"   maintain-{s[1]}")
                else:
                    await pilot.press(*(s if isinstance(s, list) else [s]))
                    await settle()
    asyncio.run(go())


def walk(lt: Any) -> None:
    lt.put_ontology(ONTOLOGY)
    lt.sync(sources())
    find = ["slash", typed("beacon kind=device"), "enter"]
    drive(lt, [*find, "e", ("save", "thing"), *["down"] * 2, "enter", typed("2"), "enter"])
    assert lt.entity(lt.lookup("inventory:beacon"))["attributes"]["floor"] == 2
    drive(lt, ["slash", typed("guest kind=device"), "enter", "m", "e", "down", "enter", typed("located"), "enter",
               typed("office"), "enter", "enter", ("save", "many"), "escape"])
    drive(lt, [*find, "e", "t", ("save", "retire"), typed("removed from the network"), "enter"])
    assert lt.lookup("inventory:beacon") is None
    lt.sync(sources())                                    # the next load still has it
    assert lt.lookup("inventory:beacon") is None
    drive(lt, ["w", ("save", "retired"), "escape", "6", ("save", "history")])
    drive(lt, ["slash", typed("fan kind=device"), "enter", "e", ("save", "phone")], size=(48, 36))


def main() -> None:
    from lattice.client import Lattice

    with tempfile.TemporaryDirectory() as tmp:
        proc, url = start(tmp)
        try:
            walk(Lattice(url, "home"))
        finally:
            proc.terminate()


if __name__ == "__main__":
    main()
