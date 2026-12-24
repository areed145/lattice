"""Capture the user guides' terminal screenshots: each use case walked through with the real `lattice` command and
its console.

Run from the repository root:

    pip install -e .
    python tools/docs_cli.py                 # every use case
    python tools/docs_cli.py fuzer           # just one

For each use case in examples/usecases it starts a throwaway Lattice, then follows the guide in
docs/tutorials/guides/<use case>.md step by step: onboarding (trial ontology, a dry run and the first sync, report, issues,
known decisions), discovery (the next syncs, events, the console's Things (and a thing's neighbors), Tree and Home tabs), review
(accept by rule, the console's queue, joins and history) and the fixes and re-sync. A command step runs the
command's own code, in this process; a console step drives the console with keys through Textual's test pilot. Each
is saved as docs/assets/cli/<use case>-<step>.svg. The pairs answered in the console are answered from the use
case's truth.json, the way the harness answers them. Steps the guide only describes ("answer the rest the same
way") run through the harness.

At the end the harness's checks run against the namespace, so a guide that stops reaching the right answer fails
here rather than in front of a reader.
"""
from __future__ import annotations

import contextlib
import io
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assets" / "cli"
sys.path.insert(0, str(ROOT / "examples" / "usecases"))
WIDTH = 104

import harness

# What each guide looks at closely: one thing that several sources describe, and one outside reference.
# Each also has a place in its hierarchy to show (path: a thing to find the place of, tree: where to start the tree
# and how deep), a slice of the review queue (queue: the filter, as typed at the console's /) and, optionally, the keys that walk the tree in
# the console (tui_tree) and the ones that draw another hierarchy as a map (tui_map).
FOCUS = {
    "homelab": {"thing": "lake/octopi", "find": "octopi", "external": None,
                "path": "lake/sensor.living_room_lamp_power", "tree": ("lake/floor/main", 2), "queue": None,
                "tui_tree": ["3", "down", "down", "right", "down", "right", "down", "right", "down", "right", "down"],
                "tui_map": ["3", "h", "v", "t", "right", "right", "right", "down", "down"], "tui_around": "proxmox:lake/pve1"},
    "fuzer": {"thing": "tag/OSB20P2001A", "find": "20-P-2001A", "external": "pi_series",
              "accept": [["--source", "ner", "--kind", "tag"]],
              "path": "tag/OSB20PT2001B", "tree": ("sys/OSB20", 2), "queue": "kind=equipment sort=impact"},
    "customers": {"thing": "person/kofinovak", "find": "Kofi Novak", "external": None,
                  "accept": [["--kind", "organization"], ["--source", "marketing", "--kind", "person"]],
                  "path": "org/lucernehealth-uk", "tree": (None, 2), "queue": "kind=person band=medium"},
}
TUI_SIZE = (130, 40)


# ---------------------------------------------------------------------------------------------- the server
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


# ---------------------------------------------------------------------------------------------- capturing
def save_svg(name: str, shown: str, ansi: str) -> None:
    """a terminal: the command as typed, then what it printed, on the docs' dark surface"""
    from rich.console import Console
    from rich.terminal_theme import TerminalTheme
    from rich.text import Text

    theme = TerminalTheme((24, 27, 31), (243, 241, 238),
                          [(17, 18, 23), (248, 113, 113), (74, 222, 128), (251, 191, 36), (54, 232, 255),
                           (241, 122, 166), (79, 194, 142), (243, 241, 238)])
    con = Console(record=True, width=WIDTH, force_terminal=True, color_system="truecolor", highlight=False,
                  file=open(os.devnull, "w"))
    for i, line in enumerate(shown.strip("\n").splitlines()):
        con.print(Text.assemble(("$ " if i == 0 else "> ", "bold #36e8ff"), (line, "bold")))
    con.print(Text.from_ansi(ansi.rstrip("\n")), soft_wrap=False)
    OUT.mkdir(parents=True, exist_ok=True)
    svg = con.export_svg(title=shown.strip().splitlines()[0][:60], theme=theme)
    (OUT / f"{name}.svg").write_text(svg)
    print(f"   {name}")


def save_tui(name: str, lt, keys: list[str], script=None) -> None:
    """the console after some keys (and, optionally, a script that drives it), saved by Textual as an SVG terminal"""
    import asyncio

    from lattice.tui import LatticeTUI

    async def go():
        app = LatticeTUI(lt, by="reviewer", refresh=0, splash=False, namespaces=[lt.ns])
        async with app.run_test(size=TUI_SIZE) as pilot:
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
        svg = svg.replace(lt.url, "http://localhost:8095")       # the throwaway port means nothing to a reader
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{name}.svg").write_text(svg)
        print(f"   {name}")
    asyncio.run(go())


def typed(text: str) -> list[str]:
    """the keys that type some text into an input"""
    names = {" ": "space", "/": "slash", ":": "colon", ".": "full_stop", "=": "equals_sign", "-": "minus",
             "_": "underscore", "@": "at"}
    return [names.get(c, c) for c in text]


class Guide:
    """one use case, followed the way its guide tells a person to"""

    def __init__(self, name: str, url: str, work: str):
        from lattice.client import Lattice

        self.name, self.url, self.work = name, url, work
        self.uc = harness.UseCase(name)
        self.lt = Lattice(url, self.uc.namespace)
        self.run = harness.Run(self.lt, self.uc)
        self.focus = FOCUS[name]

    # -- running the CLI
    def cli(self, argv: list[str]) -> str:
        """run `lattice ARGV` in this process and return what it printed (with its colors)"""
        from lattice import cli

        env = {"LATTICE_URL": self.url, "LATTICE_NAMESPACE": self.uc.namespace, "FORCE_COLOR": "1",
               "COLUMNS": str(WIDTH), "TERM": "xterm-256color", "COLORTERM": "truecolor",
               "USER": "reviewer", "LOGNAME": "reviewer"}          # who each decision is by
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                code = cli.main(argv)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        if code not in (0, None):
            print(f"   ! lattice {' '.join(argv)} exited {code}:\n{buf.getvalue()[-600:]}")
        return buf.getvalue()

    def shot(self, step: str, *argvs: list[str], shown: str | None = None, keep: int = 0) -> str:
        out = "".join(self.cli(a) for a in argvs)
        if keep and out.count("\n") > keep:
            lines = out.splitlines()
            out = "\n".join(lines[:keep] + [f"\x1b[2m… {len(lines) - keep} more lines\x1b[0m"])
        out = out.replace(self.url, "http://localhost:8095")      # the throwaway port means nothing to a reader
        save_svg(f"{self.name}-{step}", shown or "lattice " + shlex.join(argvs[0]), out)
        return out

    # -- a sync, the way the guide writes it
    def sync(self, folder: str, step: str | None = None, dry: str | None = None) -> None:
        path = f"data/{folder}"
        if dry:
            self.shot(dry, ["sync", path, "--dry-run"])
        if step:
            self.shot(step, ["sync", path])
        else:
            self.cli(["sync", path])

    # -- the truth, standing in for the person who knows the things
    def thing_of(self, e: dict) -> str:
        return harness._majority(Counter(self.uc.truth[m["ref"]] for m in e["members"]))

    def ref_of(self, thing: str, source: str | None = None) -> str:
        return self.run._refs("@" + thing + (f"#{source}" if source else ""))[0]

    def console(self, step: str, keys: list[str] = (), script=None) -> None:
        save_tui(f"{self.name}-{step}", self.lt, list(keys), script)

    def goto(self, ref: str) -> list[str]:
        return ["g", *typed(ref), "enter"]

    async def answer_pairs(self, app, pilot, settle, n: int = 2) -> None:
        """answer the first n pairs in the console's queue the way the person who knows the things would"""
        for _ in range(n):
            if not app.items:
                return
            s = app.items[app.query_one("#qtable").cursor_row]
            same = self.thing_of(self.lt.entity(s["a"])) == self.thing_of(self.lt.entity(s["b"]))
            await pilot.press("s" if same else "d")
            await settle()

    # -- the guide
    def walk(self) -> list[str]:
        uc, run = self.uc, self.run
        sc = uc.scenario
        print(f"{self.name}:")
        os.chdir(self.work)
        first, *later = uc.syncs
        cut = uc.syncs.index(sc["review_after"]) + 1 if sc.get("review_after") else len(uc.syncs)

        # 1. onboarding: the ontology with strict off, a dry run of the first sync, the sync, its report and issues
        trial = dict(uc.ontology, strict=False)
        Path("ontology.yaml").write_text(yaml.safe_dump(trial, sort_keys=False))
        self.shot("apply", ["ontology", "apply", "ontology.yaml"])
        self.sync(first, step="first-sync", dry="first-dry")
        self.shot("report", ["ontology", "check"])
        self.console("issues", ["4", "i"])
        Path("ontology.yaml").write_text(yaml.safe_dump(uc.ontology, sort_keys=False))
        self.shot("live", ["ontology", "apply", "ontology.yaml"])
        self.console("ontology", ["5"])
        known = [{"a": self.ref_of(d["a"][1:].split("#")[0], d["a"].partition("#")[2] or None),
                  "b": self.ref_of(d["b"][1:].split("#")[0], d["b"].partition("#")[2] or None),
                  "same": d["same"], "why": d.get("why", "")} for d in sc.get("known_decisions") or []]
        if known:
            Path("known.yaml").write_text(yaml.safe_dump(known, sort_keys=False))
            self.shot("known", ["import", "--decisions", "known.yaml", "--by", "migration"])
        run.follow_events()
        run.stage(f"onboarding ({first})")

        # 2. discovery: the next sync (dry run first), what happened, a thing every source describes
        seq = run.seq
        self.sync(later[0], step="sync", dry="sync-dry")
        self.shot("events", ["events", "--since", str(seq), "--limit", "14"])
        run.follow_events()
        run.stage(f"discovery ({later[0]})")
        for s in uc.syncs[2:cut]:
            self.sync(s)
            run.follow_events()
            run.stage(f"discovery ({s})")
        ref = self.ref_of(self.focus["thing"])
        self.console("find", ["2", "slash", *typed(self.focus["find"]), "enter"])
        self.console("neighbors", self.goto(ref))
        self.console("path", self.goto(self.ref_of(self.focus["path"])))
        self.console("tree", self.focus.get("tui_tree", ["3", "right", "down", "down", "right", "down"]))
        self.console("home", [])

        # 3. review: the clear matches by rule, the rest by hand, wrong joins, refusals, curation
        self._queue_seq = max([c["seq"] for c in self.lt.queue_changes(limit=10 ** 4)], default=0)
        for i, rule in enumerate(self.focus.get("accept") or []):
            if i == 0:
                self.shot("accept-dry", ["accept", *rule, "--dry-run"], keep=40)
                self.shot("accept", ["accept", *rule], keep=40)
            else:
                self.cli(["accept", *rule])
        self.console("queue", ["4"])
        if self.focus["queue"]:
            self.console("queue-slice", ["4", "slash", *typed(self.focus["queue"]), "enter"])
        self.console("review", ["4"], self.answer_pairs)
        self.console("joins", ["2", "c"])
        run.review_wrong_joins()             # the rest, the same way (the harness looks at every one)
        run.review_suggestions()
        run.review_issues()
        run.review_curation()
        overrides = sc.get("overrides") or []
        if overrides:
            self.console("set", self.goto(self.ref_of(overrides[0]["ref"][1:])))
        self.console("decisions", ["6"])
        for d in self.lt.decisions():                  # what the console and accept answered, counted the harness's way
            if d.get("by") == "reviewer" and d.get("why") == "lattice console":
                run.review["same" if d["same"] else "different"] += 1
            elif d.get("by") == "reviewer" and d.get("why") == "lattice accept":
                run.review["accepted"] += 1
        run.follow_events()
        run.stage("review", answered=dict(run.review))
        print(f"   answered: {dict(run.review)}")

        # 4. the fixes made at the sources, then the same sync again: nothing moves
        for s in uc.syncs[cut:]:
            self.sync(s, step="fixes" if s == uc.syncs[-1] else None)
            run.follow_events()
            run.stage(f"discovery ({s})")
        self.console("issues-after", ["4", "i"])
        seq = run.seq
        self.sync(uc.syncs[-1], step="resync")
        self.shot("resync-events", ["events", "--since", str(seq)])
        run.follow_events()
        run.stage(f"re-sync ({uc.syncs[-1]})")
        if self.focus["external"]:
            ext = uc.external[self.focus["external"]][0]
            self.console("lookup", self.goto(ext["ref"]))
        self.shot("queue-changes", ["events", "--queue", "--since", str(self._queue_seq)], keep=14)
        self.console("tui-tree", self.focus.get("tui_tree", ["3", "right", "down", "down", "right", "down"]))
        if self.focus.get("tui_map"):
            self.console("tui-map", self.focus["tui_map"])
        if self.focus.get("tui_around"):
            self.console("tui-around", [*self.goto(self.focus["tui_around"]), "v"])
        self.console("show-final", self.goto(ref))
        self.shot("history", ["events", "--entity", ref])
        self.console("final", [])
        run.consumers()
        run.check()
        return run.failures


def main(argv: list[str]) -> int:
    names = argv or list(harness.USE_CASES)
    bad = 0
    for name in names:
        with tempfile.TemporaryDirectory() as tmp:
            data, work = os.path.join(tmp, "db"), os.path.join(tmp, name)
            os.makedirs(data)
            shutil.copytree(os.path.join(harness.HERE, name), work)
            proc, url = start(data)
            here = os.getcwd()
            try:
                fails = Guide(name, url, work).walk()
            finally:
                os.chdir(here)
                proc.terminate()
        for f in fails:
            print(f"   FAILED {f}")
        bad += bool(fails)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
