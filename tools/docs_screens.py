"""Capture the docs' screenshots: the UI in light and dark, and the startup banner.

Run from the repository root:

    pip install -e . playwright && playwright install chromium
    python tools/docs_screens.py                    # or: CHROMIUM=/path/to/chrome python tools/docs_screens.py

It starts a throwaway Lattice on a free port, loads a small, made-up asset register (four sources that each know
part of the picture), and writes:

    docs/assets/screens/<screen>-light.png and -dark.png
    docs/assets/cli/banner.svg, help.svg and ontology-check.svg, and the console's tabs:
    console-home, console-queue, console-joins, console-issues and console-history (.svg)

`--terminal` writes only the docs/assets/cli captures, which need no browser.

The data is generic on purpose: Lattice serves any domain, so the screenshots don't lean on one.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "docs" / "assets" / "screens"
CLI = ROOT / "docs" / "assets" / "cli"
NS = "assets"

ONTOLOGY = {
    "label": "Assets",
    "description": "Equipment, places and vendors, resolved across the ERP, the maintenance system, the inventory "
                   "scanner and purchasing.",
    "kinds": {
        "site": {"label": "Site", "color": "#9b7bf7"},
        "location": {"label": "Location", "color": "#8aa6c4"},
        "equipment": {"label": "Equipment", "color": "#5b8fe0"},
        "vendor": {"label": "Vendor", "color": "#4fc28e"},
    },
    "relations": {
        "located_in": {"label": "Located in", "to": ["location", "site"]},
        "feeds": {"label": "Feeds", "from": ["equipment"], "to": ["equipment"]},
        "supplied_by": {"label": "Supplied by", "from": ["equipment"], "to": ["vendor"]},
    },
    "identifiers": {
        "serial": {"match": "exact", "normalize": ["upper", "alnum"], "unique": True},
        "asset_tag": {"match": "exact", "normalize": ["upper", "alnum"]},
        "duns": {"match": "exact", "normalize": ["digits"]},
        "description": {"match": "similar", "normalize": ["lower", "collapse"], "threshold": 0.85},
    },
    "fields": {"manufacturer": {"priority": ["cmms", "erp"]}},
    "source_priority": ["erp", "cmms", "inventory", "purchasing"],
}


def eq(key, name, ids=None, **attrs):
    return {"key": key, "kind": "equipment", "name": name, "identifiers": ids or {}, "attributes": attrs}


SOURCES = {
    "erp": [
        {"key": "S100", "kind": "site", "name": "North campus"},
        {"key": "S200", "kind": "site", "name": "Riverside depot"},
        eq("EQ-1001", "Chilled water pump 1", {"serial": "SN-40123", "asset_tag": "AT-0042"}, manufacturer="Acme",
           rating_kw=55),
        eq("EQ-1002", "Chilled water pump 2", {"serial": "SN-40124", "asset_tag": "AT-0043"}, manufacturer="Acme",
           rating_kw=55),
        eq("EQ-1003", "Air handler AHU-3", {"asset_tag": "AT-0107", "description": "air handler ahu-3 roof"}),
        eq("EQ-1004", "Main switchboard", {"asset_tag": "AT-0001"}, manufacturer="Northwind"),
        eq("EQ-1005", "Boiler 2", {"asset_tag": "AT-0211", "description": "boiler 2 plant room"}),
        {"key": "V-ACME", "kind": "vendor", "name": "Acme Pumps", "identifiers": {"duns": "04-812-7731"}},
    ],
    "cmms": [
        {"key": "LOC-B1", "kind": "location", "name": "Building 1 plant room"},
        {"key": "LOC-R", "kind": "location", "name": "Building 1 roof"},
        eq("P-17", "CHW PUMP 1", {"asset_tag": "at 0042"}, manufacturer="ACME PUMPS INC", last_service="2026-11-02"),
        eq("P-18", "CHW PUMP 2", {"serial": "sn40124"}, manufacturer="ACME PUMPS INC", last_service="2026-10-19"),
        eq("E-2", "MSB main switchboard", {"asset_tag": "AT0001"}, last_service="2026-06-30"),
        eq("G-1", "Standby generator", {"serial": "SN-77001"}, last_service="2026-12-01"),
        # Shares a tag with pump 1 but carries another serial: the join is refused and listed as an issue.
        eq("P-17B", "CHW PUMP 1 (spare motor)", {"asset_tag": "AT-0042", "serial": "SN-99120"}),
    ],
    "inventory": [
        eq("INV-5531", "AHU 3", {"description": "air handler ahu 3 roof"}, scanned="2026-12-10"),
        eq("INV-5532", "Generator 1", {"serial": "sn 77001"}, scanned="2026-12-10"),
        eq("INV-5540", "Boiler #2", {"description": "boiler #2 plant room"}, scanned="2026-12-11"),
    ],
    "purchasing": [
        {"key": "V-881", "kind": "vendor", "name": "Acme Pumps Inc.", "identifiers": {"duns": "048127731"},
         "attributes": {"terms": "net 30"}},
        {"key": "V-902", "kind": "vendor", "name": "Northwind Electric", "identifiers": {"duns": "117740052"}},
    ],
}

RELATIONS = {
    "cmms": [
        {"type": "located_in", "from": "cmms:LOC-B1", "to": "erp:S100"},
        {"type": "located_in", "from": "cmms:LOC-R", "to": "erp:S100"},
        *[{"type": "located_in", "from": f"asset_tag={t}", "to": "cmms:LOC-B1"}
          for t in ("AT-0043", "AT-0001", "AT-0211")],
        {"type": "located_in", "from": "serial=SN-40123", "to": "cmms:LOC-B1"},
        {"type": "located_in", "from": "erp:EQ-1003", "to": "cmms:LOC-R"},
        {"type": "located_in", "from": "serial=SN-77001", "to": "cmms:LOC-B1"},
        {"type": "feeds", "from": "serial=SN-77001", "to": "asset_tag=AT-0001"},
        {"type": "feeds", "from": "asset_tag=AT-0001", "to": "serial=SN-40123"},
        {"type": "feeds", "from": "asset_tag=AT-0001", "to": "asset_tag=AT-0043"},
        {"type": "feeds", "from": "asset_tag=AT-0001", "to": "erp:EQ-1003"},
    ],
    "purchasing": [
        {"type": "supplied_by", "from": "serial=SN-40123", "to": "duns=048127731"},
        {"type": "supplied_by", "from": "serial=SN-40124", "to": "duns=048127731"},
        {"type": "supplied_by", "from": "asset_tag=AT-0001", "to": "duns=117740052"},
        # A purchase order for a serial no source has: listed as an issue.
        {"type": "supplied_by", "from": "serial=SN-55012", "to": "duns=117740052"},
    ],
}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(data_dir: str) -> tuple[subprocess.Popen, str]:
    port = free_port()
    config = os.path.join(data_dir, "config.yaml")
    open(config, "w").close()                     # an empty one, so this machine's own isn't read
    env = dict(os.environ, LATTICE_DATA_DIR=data_dir, PORT=str(port), LATTICE_HOST="127.0.0.1",
               LATTICE_CONFIG=config)
    env.pop("LATTICE_TOKEN", None)
    proc = subprocess.Popen([sys.executable, "-m", "lattice", "serve"], env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if requests.get(url + "/healthz", timeout=1).ok:
                return proc, url
        except requests.ConnectionError:
            pass
        time.sleep(0.1)
    proc.kill()
    raise SystemExit("Lattice didn't start")


def load(url: str) -> None:
    api = f"{url}/api/ns/{NS}"
    requests.put(api + "/ontology", json=ONTOLOGY).raise_for_status()
    for source, records in SOURCES.items():
        requests.post(api + "/records", json={"source": source, "replace": True, "records": records}).raise_for_status()
    for source, rels in RELATIONS.items():
        requests.post(api + "/relations", json={"source": source, "replace": True, "relations": rels}).raise_for_status()


def entity_id(url: str, ref: str) -> str:
    return requests.get(f"{url}/api/ns/{NS}/lookup", params={"ref": ref}).json()["entities"][0]


def shoot(browser, url: str, name: str, hash_: str, full: bool = False) -> None:
    for scheme in ("light", "dark"):
        ctx = browser.new_context(viewport={"width": 1280, "height": 760}, color_scheme=scheme, device_scale_factor=2)
        ctx.add_init_script(f"localStorage.setItem('lattice-ns', '{NS}')")
        page = ctx.new_page()
        page.goto(f"{url}/web#{hash_}")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500 if hash_ == "graph" else 600)
        page.screenshot(path=str(SHOTS / f"{name}-{scheme}.png"), full_page=full)
        ctx.close()
    print("  ", name)


def screens(url: str) -> None:
    from playwright.sync_api import sync_playwright

    SHOTS.mkdir(parents=True, exist_ok=True)
    exe = os.environ.get("CHROMIUM")
    with sync_playwright() as p:
        browser = p.chromium.launch(**({"executable_path": exe} if exe else {}))
        pump = entity_id(url, "erp:EQ-1001")
        shoot(browser, url, "entities", "entities")
        shoot(browser, url, "entity", f"e/{pump}", full=True)
        shoot(browser, url, "graph", "graph")
        shoot(browser, url, "ontology", "ontology", full=True)
        shoot(browser, url, "suggestions", "suggestions")
        shoot(browser, url, "issues", "issues")
        # Answer one suggestion, so the History tab has a merge to show and the decision is listed.
        requests.post(f"{url}/api/ns/{NS}/decisions",
                      json={"a": "erp:EQ-1003", "b": "inventory:INV-5531", "same": True, "by": "docs",
                            "why": "same roof unit"}).raise_for_status()
        shoot(browser, url, "decided", "suggestions")
        # The next inventory scan: the same full set plus two new items. One carries pump 2's serial and joins it
        # on its own; the other is new to every source and gets a new id.
        rescan = SOURCES["inventory"] + [
            eq("INV-5560", "Pump CHW-2", {"serial": "SN 40124"}, scanned="2026-12-17"),
            eq("INV-5571", "Condenser fan 4", {"serial": "CF-20931"}, scanned="2026-12-17"),
        ]
        requests.post(f"{url}/api/ns/{NS}/records",
                      json={"source": "inventory", "replace": True, "records": rescan}).raise_for_status()
        shoot(browser, url, "discovered", f"e/{entity_id(url, 'inventory:INV-5560')}", full=True)
        shoot(browser, url, "history", "events")
        browser.close()


def _terminal(name: str, title: str, *renderables, width: int = 92) -> None:
    """save what a command prints as docs/assets/cli/<name>.svg, on the docs' dark surface"""
    from rich.console import Console
    from rich.terminal_theme import TerminalTheme

    # Grafana dark grays (the areed145 dark tokens), so the capture sits on the docs' dark surface.
    theme = TerminalTheme((24, 27, 31), (243, 241, 238),
                          [(17, 18, 23), (248, 113, 113), (74, 222, 128), (251, 191, 36), (54, 232, 255),
                           (241, 122, 166), (79, 194, 142), (243, 241, 238)])
    CLI.mkdir(parents=True, exist_ok=True)
    con = Console(record=True, width=width, force_terminal=True, color_system="truecolor", highlight=False,
                  file=open(os.devnull, "w"))
    for r in renderables:
        con.print(r)
    con.save_svg(str(CLI / f"{name}.svg"), title=title, theme=theme)
    print(f"   {name}")


def banner() -> None:
    from lattice.console import banner as make

    _terminal("banner", "lattice", make())


def console_shot(lt, name: str, keys: list[str], script=None) -> None:
    """the console after some keys, saved by Textual as docs/assets/cli/<name>.svg"""
    import asyncio

    from lattice.tui import LatticeTUI

    async def go():
        app = LatticeTUI(lt, by="reviewer", refresh=0, splash=False, namespaces=[lt.ns])
        async with app.run_test(size=(130, 40)) as pilot:
            async def settle():
                quiet = 0
                for _ in range(400):
                    await pilot.pause(0.05)
                    quiet = 0 if any(not w.is_finished for w in app.workers) else quiet + 1
                    if quiet >= 4:
                        return
            await settle()
            for k in keys:
                await pilot.press(k)
                await settle()
            if script:
                await script(app, pilot, settle)
            await pilot.pause(0.3)
            svg = app.export_screenshot(title=f"lattice  ·  {lt.ns}")
        CLI.mkdir(parents=True, exist_ok=True)
        (CLI / f"{name}.svg").write_text(svg.replace(lt.url, "http://localhost:8095"))     # not the throwaway port
        print(f"   {name}")
    asyncio.run(go())


def terminal(url: str) -> None:
    """the command line's help and checks, and the console's tabs, from the same data as the screenshots"""
    import contextlib
    import io

    import yaml
    from rich.text import Text

    from lattice import cli, console as v
    from lattice.client import Lattice

    lt = Lattice(url, NS)
    buf = io.StringIO()
    saved = {k: os.environ.get(k) for k in ("FORCE_COLOR", "COLUMNS")}
    os.environ.update(FORCE_COLOR="1", COLUMNS="104")
    try:
        with contextlib.redirect_stdout(buf):
            cli.main(["--help"])
    finally:
        for k, val in saved.items():
            os.environ.pop(k) if val is None else os.environ.__setitem__(k, val)
    _terminal("help", "lattice --help", v.banner(), Text.from_ansi(buf.getvalue().rstrip()), width=104)
    trial = {**ONTOLOGY, "strict": True, "kinds": {k: v_ for k, v_ in ONTOLOGY["kinds"].items() if k != "vendor"}}
    out = cli.check_ontology(lt, yaml.safe_load(yaml.safe_dump(trial)))
    _terminal("ontology-check", "lattice ontology check trial.yaml",
              v.report_view({k: out["report"][k] for k in ("kinds",)}, "Trying trial.yaml on assets"),
              Text("\n".join(f"  • {p}" for p in out["problems"][:3]), style="#f87171"))
    console_shot(lt, "console-home", [])
    console_shot(lt, "console-queue", ["4"])
    console_shot(lt, "console-joins", ["2", "c"])
    console_shot(lt, "console-issues", ["4", "i"])

    async def answer(app, pilot, settle):                   # one join, so History has something in it
        await pilot.press("s")
        await settle()
        await pilot.press("6")
        await settle()
    console_shot(lt, "console-history", ["4"], answer)
    for d in lt.decisions():                                # and back, so the page's screenshots start clean
        lt.undecide(d["id"])


def main() -> None:
    only_terminal = "--terminal" in sys.argv[1:]
    with tempfile.TemporaryDirectory() as data:
        proc, url = start(data)
        try:
            load(url)
            terminal(url)
            if not only_terminal:
                screens(url)
        finally:
            proc.terminate()
    banner()


if __name__ == "__main__":
    main()
