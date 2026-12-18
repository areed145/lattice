"""Capture the user guides' terminal screenshots: each use case walked through with the real `lattice` CLI.

Run from the repository root:

    pip install -e .
    python tools/docs_cli.py                 # every use case
    python tools/docs_cli.py fuzer           # just one

For each use case in examples/usecases it starts a throwaway Lattice, then follows the guide in
docs/guides/<use case>.md step by step: onboarding (trial ontology, a dry run and the first sync, report, issues,
known decisions), discovery (the next syncs, events, show, neighbors, status), review (accept by rule, suggestions,
review, joins, overrides) and the fixes and re-sync. Each step that the guide shows runs the CLI's own code, in this process, and what it prints is saved as
docs/assets/cli/<use case>-<step>.svg. The interactive review is answered from the use case's truth.json, the way
the harness answers it. Steps the guide only describes ("answer the rest the same way") run through the harness.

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
# and how deep), a slice of the review queue (queue: the filters) and, optionally, the keys that walk the tree in
# `lattice tui` (tui_tree).
FOCUS = {
    "homelab": {"thing": "lake/octopi", "find": "octopi", "external": None,
                "path": "lake/sensor.living_room_lamp_power", "tree": ("lake/floor/main", 2), "queue": None,
                "tui_tree": ["2", "down", "down", "right", "down", "right", "down", "right", "down", "right", "down"]},
    "fuzer": {"thing": "tag/OSB20P2001A", "find": "20-P-2001A", "external": "pi_series",
              "accept": [["--source", "ner", "--kind", "tag"]],
              "path": "tag/OSB20PT2001B", "tree": ("sys/OSB20", 2), "queue": ["--kind", "equipment", "--sort", "impact"]},
    "customers": {"thing": "person/kofinovak", "find": "Kofi Novak", "external": None,
                  "accept": [["--kind", "organization"], ["--source", "marketing", "--kind", "person"]],
                  "path": "org/lucernehealth-uk", "tree": (None, 2), "queue": ["--kind", "person", "--band", "medium"]},
}
TUI_SIZE = (120, 34)


# ---------------------------------------------------------------------------------------------- the server
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(data_dir: str) -> tuple[subprocess.Popen, str]:
    port = free_port()
    env = dict(os.environ, LATTICE_DATA_DIR=data_dir, PORT=str(port), LATTICE_HOST="127.0.0.1",
               LATTICE_CONFIG=os.path.join(data_dir, "none.yaml"))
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


def save_tui(name: str, lt, keys: list[str]) -> None:
    """the full-screen UI after some keys, saved by Textual as an SVG terminal"""
    import asyncio

    from lattice.tui import LatticeTUI

    async def go():
        app = LatticeTUI(lt, by="reviewer")
        async with app.run_test(size=TUI_SIZE) as pilot:
            async def settle():
                for _ in range(100):
                    await pilot.pause(0.05)
                    if not any(w.is_running for w in app.workers):
                        return
            await settle()
            for k in keys:
                await pilot.press(k)
                await settle()
            await pilot.pause(0.3)
            svg = app.export_screenshot(title=f"lattice tui  ·  {lt.ns}")
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f"{name}.svg").write_text(svg)
        print(f"   {name}")
    asyncio.run(go())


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
    def cli(self, argv: list[str], answer=None) -> str:
        """run `lattice ARGV` in this process and return what it printed (with its colors)"""
        from lattice import cli

        env = {"LATTICE_URL": self.url, "LATTICE_NAMESPACE": self.uc.namespace, "FORCE_COLOR": "1",
               "COLUMNS": str(WIDTH), "TERM": "xterm-256color", "COLORTERM": "truecolor",
               "USER": "reviewer", "LOGNAME": "reviewer"}          # who each decision is by
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        buf = io.StringIO()

        def ask(prompt: str) -> str:
            ans = answer(prompt) if answer else "q"
            buf.write(f"{prompt}\x1b[1;38;2;54;232;255m{ans}\x1b[0m\n")
            return ans

        cli._ask = ask
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                code = cli.main(argv)
        finally:
            cli._ask = cli._ASK_DEFAULT
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        if code not in (0, None):
            print(f"   ! lattice {' '.join(argv)} exited {code}:\n{buf.getvalue()[-600:]}")
        return buf.getvalue()

    def shot(self, step: str, *argvs: list[str], shown: str | None = None, answer=None, keep: int = 0) -> str:
        out = "".join(self.cli(a, answer) for a in argvs)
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

    def reviewer(self):
        """answers `lattice review`: same or different from the truth, Enter for the value pickers"""
        from lattice import console

        seen = {}
        pv, jv = console.pair_view, console.join_view

        def pair_view(s, a, b, pos=""):
            seen["pair"] = (a, b)
            return pv(s, a, b, pos)

        def join_view(e, pos=""):
            seen["join"] = e
            return jv(e, pos)

        def answer(prompt: str) -> str:
            if prompt.startswith("[s]ame"):
                a, b = seen["pair"]
                return "s" if self.thing_of(a) == self.thing_of(b) else "d"
            if prompt.startswith("[k]eep"):
                e = seen["join"]
                t = self.thing_of(e)
                for i, m in enumerate(e["members"], 1):
                    if self.uc.truth[m["ref"]] != t:
                        return f"x {i}"
                return "k"
            if prompt.lstrip().startswith("which"):
                return ""
            return "q"

        console.pair_view, console.join_view = pair_view, join_view
        return answer, lambda: setattr(console, "pair_view", pv) or setattr(console, "join_view", jv)

    # -- the guide
    def walk(self) -> list[str]:
        uc, run = self.uc, self.run
        sc = uc.scenario
        print(f"{self.name}:")
        os.chdir(self.work)
        first, *later = uc.syncs
        cut = uc.syncs.index(sc["review_after"]) + 1 if sc.get("review_after") else len(uc.syncs)

        # 1. onboarding: the ontology with strict off, a dry run of the first sync, the sync, its report and issues
        self.shot("status-new", ["status"])
        trial = dict(uc.ontology, strict=False)
        Path("ontology.yaml").write_text(yaml.safe_dump(trial, sort_keys=False))
        self.shot("apply", ["ontology", "apply", "ontology.yaml"])
        self.sync(first, step="first-sync", dry="first-dry")
        self.shot("report", ["ontology", "check"])
        self.shot("issues", ["issues"])
        if uc.ontology.get("hierarchies"):
            self.shot("hierarchies", ["hierarchies"])
        Path("ontology.yaml").write_text(yaml.safe_dump(uc.ontology, sort_keys=False))
        self.shot("live", ["ontology", "apply", "ontology.yaml"])
        self.shot("ontology", ["ontology", "show"])
        self.shot("schema", ["ontology", "graph"])
        known = [{"a": self.ref_of(d["a"][1:].split("#")[0], d["a"].partition("#")[2] or None),
                  "b": self.ref_of(d["b"][1:].split("#")[0], d["b"].partition("#")[2] or None),
                  "same": d["same"], "why": d.get("why", "")} for d in sc.get("known_decisions") or []]
        if known:
            Path("known.yaml").write_text(yaml.safe_dump(known, sort_keys=False))
            self.shot("known", ["decisions", "import", "known.yaml", "--by", "migration"])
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
        self.shot("find", ["find", self.focus["find"]])
        self.shot("show", ["show", ref])
        self.shot("neighbors", ["neighbors", ref], keep=34)
        self.shot("path", ["path", self.ref_of(self.focus["path"])])
        top, depth = self.focus["tree"]
        self.shot("tree", ["tree", *([self.ref_of(top)] if top else []), "--depth", str(depth), "--limit", "6"], keep=40)
        self.shot("status", ["status"])

        # 3. review: the clear matches by rule, the rest by hand, wrong joins, refusals, curation
        self._queue_seq = max([c["seq"] for c in self.lt.queue_changes(limit=10 ** 4)], default=0)
        for i, rule in enumerate(self.focus.get("accept") or []):
            if i == 0:
                self.shot("accept-dry", ["accept", *rule, "--dry-run"], keep=40)
                self.shot("accept", ["accept", *rule], keep=40)
            else:
                self.cli(["accept", *rule])
        self.shot("queue", ["queue", "--limit", "6"])
        if self.focus["queue"]:
            self.shot("queue-slice", ["queue", *self.focus["queue"], "--limit", "6"])
        save_tui(f"{self.name}-tui", self.lt, [])
        answer, restore = self.reviewer()
        try:
            self.shot("review", ["review", "--limit", "3"], answer=answer)
            self.cli(["review"], answer=answer)       # the rest, the same way
            self.shot("joins", ["review", "--joins", "--limit", "3"], answer=answer)
            self.cli(["review", "--joins", "--all"], answer=answer)
        finally:
            restore()
        run.review_wrong_joins()             # any wrong join the sources agree on (the harness looks at every one)
        run.review_suggestions()
        for i in self.lt.issues():
            if i["type"] == "refused" and uc.truth[i["a"]] != uc.truth[i["b"]]:
                self.shot("different", ["different", i["a"], i["b"], "--why", "not the same asset"])
                break
        run.review_issues()
        for n, o in enumerate(sc.get("overrides") or []):
            eid = run._one(o["ref"])
            vals = [f"{k}={v}" for k, v in o["fields"].items()]
            if n:
                self.cli(["set", eid, *vals])
            else:
                self.shot("set", ["set", self.ref_of(o["ref"][1:]), *vals])
        for d in self.lt.decisions():                  # what the CLI answered, counted the harness's way
            if d.get("by") == "reviewer" and "lattice review" in (d.get("why") or ""):
                run.review["split" if "--joins" in d["why"] else "same" if d["same"] else "different"] += 1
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
        self.shot("issues-after", ["issues"])
        seq = run.seq
        self.sync(uc.syncs[-1], step="resync")
        self.shot("resync-events", ["events", "--since", str(seq)])
        run.follow_events()
        run.stage(f"re-sync ({uc.syncs[-1]})")
        if self.focus["external"]:
            ext = uc.external[self.focus["external"]][0]
            self.shot("lookup", ["show", ext["ref"]])
        self.shot("queue-changes", ["queue", "--changes", "--since", str(self._queue_seq)], keep=14)
        save_tui(f"{self.name}-tui-tree", self.lt,
                 self.focus.get("tui_tree", ["2", "right", "down", "down", "right", "down"]))
        self.shot("show-final", ["show", ref])
        self.shot("history", ["events", "--entity", ref])
        self.shot("final", ["status"])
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
