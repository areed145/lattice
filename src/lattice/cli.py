"""The ``lattice`` command: ``lattice`` opens the keyboard console; ``lattice serve`` runs Lattice headless.

There are two ways to run Lattice, and a third for scripts:

* **Interactive**: ``lattice`` opens the console (:mod:`lattice.tui`) on a running Lattice. Everything a person does
  by hand happens there: see what's in it, clear the review queue, search entities and correct them (set a value,
  split a record off), browse hierarchies and neighbors, read the ontology, issues and history, undo a decision.
* **Headless**: ``lattice serve`` runs the service: the HTTP API and the page.
* **Scripting**: the few steps a pipeline or a cron job runs without a person: ``sync``, ``push``, ``resolve``,
  ``ontology check|apply|show``, ``accept``, ``edit``, ``events``, ``export`` and ``import``. Anything else a program needs is
  in the HTTP API or :class:`lattice.client.Lattice`.

    lattice                                        # the console, on $LATTICE_URL
    lattice serve                                  # the service
    lattice ontology check ontology.yaml           # try an ontology against the data before applying it
    lattice sync exports/ --dry-run                # what each source's full set would change

The console and the scripting commands talk to a running Lattice over its HTTP API, through
:class:`lattice.client.Lattice`: ``--url`` (``$LATTICE_URL``), ``--token`` (``$LATTICE_TOKEN``) and
``-n/--namespace`` (``$LATTICE_NAMESPACE``, or the only namespace there is). Commands take ``--json`` for the API's
own output.

Exit codes: 0 done, 1 something to look at (``ontology check`` found problems, a dry run would be refused),
2 a usage error, an error from Lattice, or Lattice can't be reached.
"""
from __future__ import annotations

import argparse
import csv
import getpass
import io
import json
import os
import sys
import time

from . import cli_edits

DEFAULT_URL = "http://localhost:8095"
RECORD_FIELDS = {"key", "kind", "name", "source", "observed_at"}
RELATION_FIELDS = {"key", "type", "from", "to", "source", "valid_from", "valid_to", "confidence"}


class Fail(Exception):
    """a message for the user, and the exit code"""

    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


# ---------------------------------------------------------------------------------------------- input files

def read_rows(path: str, kind: str, fmt: str | None = None, raw_csv: bool = False) -> list[dict]:
    """A file of records or relations -> a list of them. JSON (a list, or {"records": [...]}), JSON Lines, or CSV.
    "-" reads standard input. In CSV, ``id.<scheme>`` columns are identifiers, ``attr.<name>`` and any other
    column that isn't a field are attributes, and empty cells are left out."""
    if path == "-":
        text, name = sys.stdin.read(), ""
    else:
        try:
            with open(path, encoding="utf-8-sig") as f:
                text, name = f.read(), path.lower()
        except OSError as e:
            raise Fail(f"can't read {path}: {e.strerror}")
    fmt = fmt or ("csv" if name.endswith(".csv") else "jsonl" if name.endswith((".jsonl", ".ndjson")) else
                  "yaml" if name.endswith((".yaml", ".yml")) else "json")
    try:
        if fmt == "csv":
            rows = csv.DictReader(io.StringIO(text))
            return [{k.strip(): v for k, v in r.items() if k} for r in rows] if raw_csv else [_csv_row(r, kind) for r in rows]
        if fmt == "jsonl":
            return [json.loads(ln) for ln in text.splitlines() if ln.strip()]
        if fmt == "yaml":
            import yaml
            doc = yaml.safe_load(text)
        else:
            doc = json.loads(text) if text.strip() else []
    except (ValueError, csv.Error) as e:
        raise Fail(f"{path}: not valid {fmt.upper()}: {e}")
    rows = doc.get(kind) if isinstance(doc, dict) else doc
    if not isinstance(rows, list):
        raise Fail(f"{path}: expected a list of {kind}, or {{\"{kind}\": [...]}}")
    return rows


def _csv_row(row: dict, kind: str) -> dict:
    fields = RECORD_FIELDS if kind == "records" else RELATION_FIELDS
    out: dict = {}
    for col, v in row.items():
        if col is None or v is None or v == "":
            continue
        col = col.strip()
        if col.startswith("id.") and kind == "records":
            out.setdefault("identifiers", {})[col[3:]] = v
        elif col.startswith("attr."):
            out.setdefault("attributes", {})[col[5:]] = v
        elif col in fields:
            out[col] = float(v) if col == "confidence" else v
        else:
            out.setdefault("attributes", {})[col] = v
    return out


# ---------------------------------------------------------------------------------------------- helpers

def _console(stderr: bool = False):
    from rich.console import Console
    return Console(highlight=False, soft_wrap=False, stderr=stderr)


def _dump(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _client(a, need_ns: bool = True):
    from .client import Lattice
    url = (a.url or os.environ.get("LATTICE_URL") or DEFAULT_URL).rstrip("/")
    token = a.token or os.environ.get("LATTICE_TOKEN") or None
    ns = a.namespace or os.environ.get("LATTICE_NAMESPACE") or ""
    if need_ns and not ns:
        names = [n["name"] for n in Lattice(url, "-", token=token).service()["namespaces"]]
        if len(names) != 1:
            raise Fail("which namespace? Pass -n NAME or set $LATTICE_NAMESPACE" +
                       (f" (there are: {', '.join(names)})" if names else " (there are none yet)"))
        ns = names[0]
    return Lattice(url, ns or "-", token=token)


def _who(a) -> str:
    if getattr(a, "by", None):
        return a.by
    try:
        return getpass.getuser()
    except Exception:  # no user name in this environment
        return "cli"


# ---------------------------------------------------------------------------------------------- commands

def cmd_serve(a) -> int:
    from .app import main as serve
    serve(config_path=a.config, host=a.host, port=a.port, data_dir=a.data_dir)
    return 0


def _load_yaml(path: str) -> dict:
    import yaml
    try:
        with open(path) as f:
            doc = yaml.safe_load(f) or {}
    except OSError as e:
        raise Fail(f"can't read {path}: {e.strerror}")
    except yaml.YAMLError as e:
        raise Fail(f"{path}: not valid YAML: {e}")
    if not isinstance(doc, dict):
        raise Fail(f"{path}: an ontology is a mapping")
    return doc


def cmd_ontology(a) -> int:
    lt = _client(a)
    con = _console()
    if a.action == "show":                     # the YAML to edit and check in; the console's Ontology tab draws it
        if a.json:
            _dump(lt.ontology())
        else:
            print(lt.ontology_yaml(), end="")
        return 0
    if a.action == "apply":
        doc = _load_yaml(a.file)
        lt.put_ontology(doc)
        info = lt.info()
        if a.json:
            _dump(info)
            return 0
        con.print(f"Applied {a.file} to [bold]{lt.ns}[/]: {info['entities']} entities, "
                  f"{info['suggestions']} suggestions, {info['issues']} issues.")
        return 0
    # check
    from .console import report_view
    if not a.file:
        rep = lt.ontology_report()
        problems = _problems(rep)
        if a.json:
            _dump({"report": rep, "problems": problems})
        else:
            con.print(report_view(rep, f"Ontology report: {lt.ns}"))
            _print_problems(con, problems)
        return 1 if problems else 0
    out = check_ontology(lt, _load_yaml(a.file))
    if a.json:
        _dump(out)
    else:
        con.print(report_view(out["report"], f"Trying {a.file} on {lt.ns}"))
        before, after = out["before"], out["after"]
        con.print(f"\n{'':<12}{'now':>8}{'with it':>10}")
        for k in ("entities", "suggestions", "issues"):
            d = after[k] - before[k]
            con.print(f"{k:<12}{before[k]:>8}{after[k]:>10}  " + (f"[dim]({d:+d})[/]" if d else ""))
        _print_problems(con, out["problems"])
        if not out["problems"]:
            con.print("[green]No problems.[/] Apply it with `lattice ontology apply " + a.file + "`.")
    return 1 if out["problems"] else 0


def _problems(rep: dict, strict: bool = False) -> list[str]:
    out = []
    und = rep.get("undeclared") or {}
    for k, label in (("kinds", "kind"), ("relations", "relation type"), ("identifiers", "identifier scheme")):
        for name in und.get(k) or []:
            out.append(f"{label} {name or '(none)'} is used but not declared" + (", so strict will refuse it on the next sync" if strict else ""))
    for x in rep.get("disallowed_relations") or []:
        out.append(f"relation {x['id']} ({x['type']}) goes from {x['from_kind']} to {x['to_kind']}, which the ontology doesn't allow")
    return out


def _print_problems(con, problems: list[str]) -> None:
    from .console import BAD

    if problems:
        con.print(f"\n[bold {BAD}]{len(problems)} problem{'s' * (len(problems) != 1)}[/]")
        for p in problems:
            con.print(f"  [{BAD}]•[/] {p}")


def check_ontology(lt, doc: dict) -> dict:
    """Try an ontology on a copy of the namespace, in memory, and compare. Nothing on the server changes."""
    from .ontology import Ontology
    from .store import Store
    try:
        Ontology(doc)
    except ValueError as e:
        raise Fail(f"the ontology isn't valid: {e}", 1)
    info = lt.info()
    export = lt.export()
    s = Store(":memory:")
    s.import_("trial", export)
    s.set_ontology("trial", doc)
    rep = s.ontology_report("trial")
    after = {"entities": s.entities("trial", limit=0)["total"], "suggestions": len(s.suggestions("trial", limit=10 ** 6)),
             "issues": len(s.issues("trial"))}
    before = {k: info[k] for k in after}
    return {"report": rep, "before": before, "after": after, "problems": _problems(rep, bool(doc.get("strict")))}


def cmd_push(a) -> int:
    lt = _client(a)
    rows = read_rows(a.file, a.what, a.format)
    con = _console()
    if a.replace and not a.force:
        if not rows:
            raise Fail(f"{a.file} has no {a.what}: with --replace that would remove every one of {a.source}'s {a.what}. "
                       "Pass --force if that's what you mean.")
        if a.what == "records":
            now = next((s["records"] for s in lt.sources() if s["source"] == a.source), 0)
            if now and len(rows) < now * a.min_ratio:
                raise Fail(f"{a.file} has {len(rows)} records, but {a.source} has {now} now: --replace would remove "
                           f"{now - len(rows)}. Pass --force if the source really shrank.")
    if a.what == "records":
        res = lt.put_records(a.source, rows, replace=a.replace, resolve=not a.no_resolve)
    else:
        res = lt.put_relations(a.source, rows, replace=a.replace)
    if a.json:
        _dump(res)
        return 0
    from .console import push_view
    con.print(push_view(a.what, a.source, res))
    return 0


def cmd_resolve(a) -> int:
    res = _client(a).resolve()
    if a.json:
        _dump(res)
    else:
        _console().print(f"{res['entities']} entities, {res['changed']} changed, {res.get('issues', 0)} issues")
    return 0


def cmd_events(a) -> int:
    lt = _client(a)
    con = _console()
    if a.queue:
        return _queue_changes(lt, con, a)
    from .console import event_line
    since = a.since
    types = [t.strip() for v in a.type or [] for t in v.split(",") if t.strip()] or None
    bad = [t for t in types or [] if t not in ("mint", "merge", "split", "retire")]
    if bad:
        raise Fail(f"--type: mint, merge, split or retire, not {', '.join(bad)}")
    while True:
        evs = lt.events(since=since, limit=a.limit, types=types, entity=a.entity)
        for ev in evs:
            if a.json:
                print(json.dumps(ev, default=str), flush=True)      # JSON Lines, so --follow can be piped
            else:
                con.print(event_line(ev), no_wrap=True, overflow="ellipsis")
            since = ev["seq"]
        if not a.follow:
            if not evs and not a.json:
                con.print(f"[dim]No events after {a.since}.[/]")
            return 0
        if len(evs) < a.limit:
            time.sleep(a.interval)


def _queue_changes(lt, con, a) -> int:
    """review pairs as they open and close, for a work system to follow"""
    from .console import queue_change_line
    since = a.since
    while True:
        cs = lt.queue_changes(since=since, limit=a.limit)
        for c in cs:
            if a.json:
                print(json.dumps(c, default=str), flush=True)
            else:
                con.print(queue_change_line(c), no_wrap=True, overflow="ellipsis")
            since = c["seq"]
        if not a.follow:
            if not cs and not a.json:
                con.print(f"[dim]No queue changes after {a.since}.[/]")
            return 0
        if len(cs) < a.limit:
            time.sleep(a.interval)


SYNC_EXTS = (".json", ".yaml", ".yml", ".jsonl", ".ndjson", ".csv")


def read_sync_dir(path: str, only: list[str] | None = None) -> list[dict]:
    """A folder of per-source files -> sync batches. <source>.json or .yaml holds {"records": [...], "relations":
    [...]}: a key that's there replaces that part of the source, one that's missing leaves it alone. A .csv or
    .jsonl holds records only; <source>.relations.csv (or .jsonl) holds its relations."""
    if not os.path.isdir(path):
        raise Fail(f"{path} isn't a folder: sync reads one file per source from a folder (lattice push sends one file)")
    batches: dict[str, dict] = {}
    for fn in sorted(os.listdir(path)):
        stem, ext = os.path.splitext(fn)
        if ext.lower() not in SYNC_EXTS or fn.startswith("."):
            continue
        what = "records"
        if stem.endswith(".relations"):
            stem, what = stem[:-len(".relations")], "relations"
        elif stem.endswith(".records"):
            stem = stem[:-len(".records")]
        if only and stem not in only:
            continue
        full = os.path.join(path, fn)
        b = batches.setdefault(stem, {"source": stem})
        if ext.lower() in (".json", ".yaml", ".yml") and what == "records":
            import yaml
            try:
                with open(full, encoding="utf-8-sig") as f:
                    doc = yaml.safe_load(f) if ext.lower() != ".json" else json.load(f)
            except (OSError, ValueError, yaml.YAMLError) as e:
                raise Fail(f"{full}: {e}")
            if isinstance(doc, list):
                b["records"] = doc
            elif isinstance(doc, dict) and ("records" in doc or "relations" in doc):
                for k in ("records", "relations"):
                    if k in doc:
                        if not isinstance(doc[k], list):
                            raise Fail(f"{full}: {k} should be a list")
                        b[k] = doc[k]
            else:
                raise Fail(f"{full}: expected {{\"records\": [...], \"relations\": [...]}} or a list of records")
        else:
            b[what] = read_rows(full, what)
    if not batches:
        raise Fail(f"no source files in {path} (one per source: <source>.json, .yaml, .csv or .jsonl)")
    if only:
        missing = sorted(set(only) - set(batches))
        if missing:
            raise Fail(f"no file in {path} for {', '.join(missing)}")
    return list(batches.values())


def cmd_sync(a) -> int:
    lt = _client(a)
    batches = read_sync_dir(a.dir, a.only)
    res = lt.sync(batches, dry_run=a.dry_run, force=a.force, min_ratio=a.min_ratio)
    if a.json:
        _dump(res)
        return 0
    from .console import sync_view
    con = _console()
    con.print(sync_view(res))
    if a.dry_run and res.get("shrinks"):
        con.print(_warn("A real sync would be refused: " + "; ".join(res["shrinks"]) + ". Pass --force if the sources really shrank."))
        return 1
    return 0


def _warn(msg: str):
    from rich.text import Text

    from .console import WARN
    return Text(msg, style=WARN)


def _sides_match(s: dict, a) -> bool:
    """whether a suggestion fits accept's filters"""
    if s["score"] < a.min_score:
        return False
    if a.identifier and not any(r.get("identifier") == a.identifier for r in s.get("reasons") or []):
        return False
    if a.kind:
        kinds = {s.get("a_kind") or "", s.get("b_kind") or ""}
        if a.kind not in kinds or not kinds <= {a.kind, ""}:
            return False
    if a.source and [a.source] not in (s.get("a_sources"), s.get("b_sources")):
        return False
    return not a.match or any(r.get("match") == a.match for r in s.get("reasons") or [])


def clear_matches(sugs: list[dict], one_side: str | None = None) -> tuple[list, list]:
    """The pairs a rule can settle without a person -> (those, the rest). A pair is clear when it is each side's
    single best match. With one_side (accept's --source), the side made only of that source's records must be
    single best, and the other side only best: several mentions may join one tag, but a mention with two equally
    good tags is a choice for a person."""
    scores: dict[str, list] = {}
    for s in sugs:
        for x in (s["a"], s["b"]):
            scores.setdefault(x, []).append(s["score"])

    def best(x, score):
        return max(scores[x]) == score

    def only(x, score):
        return best(x, score) and scores[x].count(score) == 1

    def ok(s):
        a, b, sc = s["a"], s["b"], s["score"]
        if one_side:
            la, lb = s.get("a_sources") == [one_side], s.get("b_sources") == [one_side]
            if la != lb:
                leaf, hub = (a, b) if la else (b, a)
                return only(leaf, sc) and best(hub, sc)
        return only(a, sc) and only(b, sc)
    clear = [s for s in sugs if ok(s)]
    return clear, [s for s in sugs if s not in clear]


def cmd_accept(a) -> int:
    """answer "same thing" for every suggestion that fits a rule, at once"""
    lt = _client(a)
    if not (a.min_score or a.identifier or a.kind or a.source or a.match):
        raise Fail("accept answers many pairs at once, so give it a rule: --min-score, --identifier, --kind, --source "
                   "or --match (see `lattice accept --help`)")
    sugs = [s for s in lt.suggestions(limit=10 ** 4) if _sides_match(s, a)]
    clear, unsure = clear_matches(sugs, a.source)
    if a.limit:
        clear = clear[:a.limit]
    from .console import accept_table
    con = _console()
    if a.json:
        out = {"accepted": [] if a.dry_run else None, "pairs": clear, "left_for_review": unsure}
        if not a.dry_run and clear:
            out["accepted"] = lt.decide_many([{"a": s["a"], "b": s["b"], "same": True} for s in clear], by=_who(a),
                                             why=a.why or "lattice accept")
        _dump(out)
        return 0
    if not clear:
        con.print("No suggestion fits that rule." + (f" {len(unsure)} fit it, but aren't each other's clear best match: review them." if unsure else ""))
        return 0
    con.print(accept_table(clear))
    if unsure:
        con.print(_warn(f"{len(unsure)} more fit the rule but aren't each other's clear best match: left for the console's review queue."))
    if a.dry_run:
        con.print(f"Dry run: {len(clear)} pair{'s' * (len(clear) != 1)} would be joined. Run it again without --dry-run to join them.")
        return 0
    res = lt.decide_many([{"a": s["a"], "b": s["b"], "same": True} for s in clear], by=_who(a), why=a.why or "lattice accept")
    left = len(lt.suggestions(limit=10 ** 4))
    con.print(f"Joined {len(res['ids'])} pair{'s' * (len(res['ids']) != 1)} (decisions {res['ids'][0]} to {res['ids'][-1]}), "
              f"now {res['resolve']['entities']} entities. "
              + (f"{left} suggestion{'s' * (left != 1)} left." if left else "No suggestions left."))
    return 0


def cmd_export(a) -> int:
    from .formats import FORMATS
    lt = _client(a)
    fmt = a.format or _format_from_name(a.output) or "json"
    if fmt not in FORMATS:
        raise Fail(f"format: one of {', '.join(FORMATS)}")
    if fmt == "neo4j" and not a.output and sys.stdout.isatty():
        raise Fail("neo4j is a zip: pass -o FILE.zip")
    body = lt.export(fmt)
    data = (json.dumps(body, indent=2, default=str) + "\n").encode() if fmt == "json" else body
    if a.output:
        with open(a.output, "wb") as f:
            f.write(data)
        _console(stderr=True).print(f"[dim]{lt.ns} as {fmt}:[/] {a.output} ({len(data):,} bytes)")
    else:
        sys.stdout.buffer.write(data)
        sys.stdout.flush()
    return 0


def _format_from_name(path: str | None) -> str | None:
    """guess a format from an output file's name: crosswalk.csv, entities.jsonl, x.graphml, x.zip, ..."""
    if not path:
        return None
    name = os.path.basename(path).lower()
    for f in ("crosswalk.csv", "entities.csv", "entities.jsonl", "relations.csv"):
        if name.endswith(f) or name.endswith(f.replace(".", "-")):
            return f
    return {".graphml": "graphml", ".zip": "neo4j", ".json": "json"}.get(os.path.splitext(name)[1])


def cmd_import(a) -> int:
    if a.decisions:
        return cmd_decisions_import(a)
    lt = _client(a)
    try:
        with open(a.file) as f:
            doc = json.load(f)
    except OSError as e:
        raise Fail(f"can't read {a.file}: {e.strerror}")
    except ValueError as e:
        raise Fail(f"{a.file}: not valid JSON: {e}")
    if not isinstance(doc, dict) or "records" not in doc:
        raise Fail(f"{a.file} isn't a Lattice export (from `lattice export`). To load a source, use `lattice push records`; for a list of decisions, `lattice import --decisions`.")
    res = lt.import_(doc)
    if a.json:
        _dump(res)
    else:
        _console().print(f"Imported {a.file} into [bold]{lt.ns}[/]: {res['entities']} entities, {len(doc.get('records') or [])} records, "
                         f"{len(doc.get('decisions') or [])} decisions.")
    return 0


def _truthy(v) -> bool:
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("true", "yes", "y", "1", "same"):
        return True
    if s in ("false", "no", "n", "0", "different"):
        return False
    raise ValueError(f"same: {v!r} isn't true or false")


def cmd_decisions_import(a) -> int:
    """decisions from a file: a, b, same (true/false, yes/no, same/different), and optionally by and why"""
    lt = _client(a)
    rows = read_rows(a.file, "decisions", a.format, raw_csv=True)
    made, failed = 0, []
    for i, r in enumerate(rows, 1):
        try:
            if not r.get("a") or not r.get("b") or "same" not in r:
                raise ValueError("needs a, b and same")
            lt.decide(r["a"], r["b"], same=_truthy(r["same"]), by=r.get("by") or _who(a), why=r.get("why") or a.why or "")
            made += 1
        except Exception as e:  # report every bad row, not just the first
            failed.append({"row": i, "a": r.get("a"), "b": r.get("b"), "error": str(e)})
    if a.json:
        _dump({"decided": made, "failed": failed})
    else:
        from .console import BAD

        con = _console()
        con.print(f"{made} decision{'s' * (made != 1)} recorded" + (f", {len(failed)} failed:" if failed else "."))
        for f in failed:
            con.print(f"  [{BAD}]row {f['row']}[/] {f['a']} / {f['b']}: {f['error']}")
    return 1 if failed else 0


# ---------------------------------------------------------------------------------------------- parser

def _formatter():
    """rich-argparse help in the logo's colors, or plain argparse if it isn't installed"""
    try:
        from rich_argparse import RichHelpFormatter
    except ImportError:  # pragma: no cover
        return argparse.HelpFormatter
    from .console import ACCENT, DIM, INK
    RichHelpFormatter.styles.update({
        "argparse.args": ACCENT, "argparse.groups": f"bold {INK}", "argparse.metavar": ACCENT,
        "argparse.prog": f"bold {ACCENT}", "argparse.help": "default", "argparse.text": "default",
        "argparse.syntax": f"bold {ACCENT}", "argparse.default": f"italic {DIM}",
    })
    RichHelpFormatter.group_name_formatter = str.title
    return RichHelpFormatter


CONN_HELP = {
    "url": f"Lattice's address (default $LATTICE_URL, then {DEFAULT_URL})",
    "token": "API token for writes (default $LATTICE_TOKEN)",
    "namespace": "namespace (default $LATTICE_NAMESPACE, or the only one there is)",
}


def build_parser() -> argparse.ArgumentParser:
    from . import __version__
    fmt = _formatter()

    def connection(g, default):
        g.add_argument("--url", default=default, help=CONN_HELP["url"])
        g.add_argument("--token", default=default, help=CONN_HELP["token"])
        g.add_argument("-n", "--namespace", default=default, help=CONN_HELP["namespace"])

    # the connection options work before the command or after it; after it, SUPPRESS keeps an unset one from
    # hiding a value given before
    conn = argparse.ArgumentParser(add_help=False)
    connection(conn.add_argument_group("connection"), argparse.SUPPRESS)
    out = argparse.ArgumentParser(add_help=False)
    out.add_argument("--json", action="store_true", help="print the API's JSON instead of a table")

    ap = argparse.ArgumentParser(
        prog="lattice", formatter_class=fmt,
        description="Entity resolution and relationships. Run `lattice` for the keyboard console, or "
                    "`lattice serve` to run headless.",
        epilog="Console keys: 1-6 tabs, g go to, / filter, s same, d different, u undo, ? help, q quit. "
               "Run `lattice <command> --help` for a command's options. Docs: https://areed145.github.io/lattice/")
    ap.add_argument("-V", "--version", action="version", version=f"lattice {__version__}")
    con = ap.add_argument_group("console (the default)")
    connection(con, None)
    con.add_argument("--by", help="who is deciding, on every decision the console records (default: your user name)")
    con.add_argument("--refresh", type=float, default=30.0, metavar="SECONDS",
                     help="seconds between automatic refreshes, 0 for never (default 30)")
    con.add_argument("--tab", metavar="NAME", default="home",
                     help="open on this tab: home, things, tree, review, ontology or history")
    con.add_argument("--no-splash", action="store_true", help="skip the banner at launch")

    sub = ap.add_subparsers(dest="cmd", metavar="<command>", title="headless and scripting")

    def add(name, help, parents=(), **kw):
        return sub.add_parser(name, help=help, description=kw.pop("description", help), formatter_class=fmt,
                              parents=list(parents), **kw)

    p = add("serve", "run headless: the HTTP API and the page",
            description="Run Lattice as a service: the HTTP API (docs at /docs) and the page. The Docker image runs "
                        "this.")
    p.add_argument("--config", help="config file (default $LATTICE_CONFIG, then /etc/lattice/config.yaml)")
    p.add_argument("--host", help="address to listen on (default 0.0.0.0)")
    p.add_argument("--port", type=int, help="port (default $PORT, then 8095)")
    p.add_argument("--data-dir", help="where the database lives (default $LATTICE_DATA_DIR, then /var/lib/lattice)")
    p.set_defaults(fn=cmd_serve)

    p = add("sync", "send a folder of sources' full sets at once, then resolve once", (conn, out),
            description="Send every source's full set from a folder, one file per source, then resolve once. "
                        "<source>.json or .yaml holds {\"records\": [...], \"relations\": [...]}: a key that's there "
                        "replaces that part of the source, a missing one leaves it alone. A .csv or .jsonl file holds "
                        "records; <source>.relations.csv holds relations. --dry-run says what would change first.")
    p.add_argument("dir", help="the folder")
    p.add_argument("--dry-run", action="store_true", help="change nothing: show what each source would change and which ids would move")
    p.add_argument("--only", action="append", metavar="SOURCE", help="only this source's file (repeatable)")
    p.add_argument("--force", action="store_true", help="send even a source whose records shrank a lot")
    p.add_argument("--min-ratio", type=float, default=0.5, metavar="R",
                   help="refuse a source whose records would fall below R times what it has now (default 0.5)")
    p.set_defaults(fn=cmd_sync)

    p = add("push", "send one source's records or relations from a file")
    psub = p.add_subparsers(dest="what", metavar="<records|relations>", required=True)
    for what in ("records", "relations"):
        o = psub.add_parser(what, parents=[conn, out], formatter_class=fmt,
                            help=f"send {what} from JSON, JSON Lines, YAML or CSV",
                            description=f"Send {what} from JSON, JSON Lines, YAML or CSV. In CSV, id.<scheme> columns are "
                                        "identifiers, and attr.<name> or any other column is an attribute.")
        o.add_argument("source", help="the source these come from")
        o.add_argument("file", help="the file, or - for standard input")
        o.add_argument("--format", choices=["json", "jsonl", "yaml", "csv"], help="the file's format (default: from its extension)")
        o.add_argument("--replace", action="store_true", help=f"this is the source's full set: its {what} not in the file are removed")
        o.add_argument("--force", action="store_true", help="with --replace, send even an empty or much smaller set")
        if what == "records":
            o.add_argument("--min-ratio", type=float, default=0.5, metavar="R",
                           help="with --replace, refuse a set smaller than R times what the source has now (default 0.5)")
            o.add_argument("--no-resolve", action="store_true", help="don't resolve after this batch (run `lattice resolve` after the last)")
    p.set_defaults(fn=cmd_push)

    add("resolve", "resolve the namespace again", (conn, out)).set_defaults(fn=cmd_resolve)

    p = add("ontology", "check, apply or print a namespace's ontology (the console's Ontology tab draws it)")
    osub = p.add_subparsers(dest="action", metavar="<action>", required=True)
    o = osub.add_parser("check", parents=[conn, out], formatter_class=fmt,
                        help="try an ontology file on a copy of the namespace and report, without changing anything; "
                             "with no file, report on the current one. Exits 1 when it finds problems")
    o.add_argument("file", nargs="?", help="ontology YAML to try")
    o = osub.add_parser("apply", help="set the ontology from a YAML file (resolves the namespace again)", parents=[conn, out], formatter_class=fmt)
    o.add_argument("file")
    osub.add_parser("show", help="print the ontology as YAML (or --json), to edit and check in", parents=[conn, out], formatter_class=fmt)
    p.set_defaults(fn=cmd_ontology)

    p = add("accept", "answer \"same thing\" for every suggestion that fits a rule, at once", (conn, out),
            description="Answer \"same thing\" for every suggestion that fits a rule, at once, and resolve once. "
                        "Rules combine: --source ner --kind tag joins each mention to the one tag it was matched to. "
                        "A pair is joined only when it is one side's single best match and the other side's best: "
                        "several mentions can join one tag, but a mention with two equally good matches is left for "
                        "review in the console. Use --dry-run first; each answer is an ordinary decision, which the "
                        "console's History tab can undo.")
    p.add_argument("--min-score", type=float, default=0.0, help="only pairs scoring at least this")
    p.add_argument("--identifier", metavar="SCHEME", help="only pairs suggested by this identifier")
    p.add_argument("--match", choices=["same", "similar"], help="only pairs whose evidence is an equal value, or a close one")
    p.add_argument("--kind", help="only pairs of this kind (a side with no kind, such as a mention, counts)")
    p.add_argument("--source", help="only pairs where one side is only this source's records (a mention not linked yet, say)")
    p.add_argument("--limit", type=int, default=0, help="join at most this many")
    p.add_argument("--dry-run", action="store_true", help="list the pairs, join nothing")
    p.add_argument("--by", help="who is deciding (default: your user name)")
    p.add_argument("--why", help="a note stored with each decision (default: lattice accept)")
    p.set_defaults(fn=cmd_accept)

    cli_edits.add_parser(add, conn, out, fmt)

    p = add("events", "the history for downstream systems: new, merged, split and retired ids, or review pairs opening and closing",
            (conn, out),
            description="The history, oldest first: new, merged, split and retired ids. With --queue, review pairs as "
                        "they open and close instead, each close with its reason, for a work system to follow (who "
                        "works the queue, and by when, is its business). -f keeps following; --json prints JSON Lines.")
    p.add_argument("--since", type=int, default=0, help="only after this sequence number")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--type", action="append", metavar="TYPE", help="only mint, merge, split or retire (repeatable, or comma-separated)")
    p.add_argument("--entity", metavar="REF", help="only events about this entity (an id, former id, source:key or scheme=value)")
    p.add_argument("--queue", action="store_true", help="review pairs opening and closing, instead of id events")
    p.add_argument("-f", "--follow", action="store_true", help="keep printing new ones as they happen")
    p.add_argument("--interval", type=float, default=5.0, help="with --follow, seconds between checks")
    p.set_defaults(fn=cmd_events)

    from .formats import FORMATS
    p = add("export", "save the namespace: a backup, or a format other tools read", (conn,),
            description="Save the namespace. json is Lattice's own export, for a backup or a move to another server "
                        "(`lattice import` reads it). crosswalk.csv (each record's entity), entities.csv and "
                        "entities.jsonl (the merged entities), relations.csv, graphml (Gephi, yEd, NetworkX) and "
                        "neo4j (a zip for neo4j-admin database import) are for reading elsewhere.")
    p.add_argument("-f", "--format", choices=list(FORMATS), metavar="FORMAT",
                   help=f"{', '.join(FORMATS)} (default: from -o's name, then json)")
    p.add_argument("-o", "--output", help="write here instead of standard output")
    p.set_defaults(fn=cmd_export)

    p = add("import", "load a Lattice export into an empty namespace, or a list of decisions", (conn, out),
            description="Load a file from `lattice export` (json) into an empty namespace, keeping its ids. With "
                        "--decisions, record decisions from a file instead (CSV, JSON or JSON Lines with a, b and "
                        "same, and optionally by and why), such as an old system's alias list.")
    p.add_argument("file", help="the file")
    p.add_argument("--decisions", action="store_true", help="the file is a list of decisions")
    p.add_argument("--format", choices=["json", "jsonl", "yaml", "csv"], help="with --decisions: the file's format (default: from its extension)")
    p.add_argument("--by", help="with --decisions: who decided, where a row doesn't say (default: your user name)")
    p.add_argument("--why", help="with --decisions: a note, where a row doesn't have one")
    p.set_defaults(fn=cmd_import)
    return ap


def _wants_help(argv: list[str]) -> bool:
    return bool(argv) and argv[0] in ("-h", "--help", "help")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = build_parser()
    if _wants_help(argv):
        from .console import print_banner
        print_banner()
        ap.print_help()
        return 0
    a = ap.parse_args(argv)
    fn = cmd_console if not a.cmd else a.fn
    import requests

    from .client import LatticeError
    try:
        return fn(a)
    except Fail as e:
        _err(str(e))
        return e.code
    except LatticeError as e:
        _err(f"Lattice said {e}")
        return 2
    except requests.ConnectionError:
        url = (getattr(a, "url", None) or os.environ.get("LATTICE_URL") or DEFAULT_URL)
        _err(f"can't reach Lattice at {url}. Start it with `lattice serve`, or point --url or $LATTICE_URL at it.")
        return 2
    except KeyboardInterrupt:
        return 130


def cmd_console(a) -> int:
    """the keyboard console, on a running Lattice"""
    try:
        from .tui import MOVED, TABS, run_tui
    except ImportError as e:  # textual isn't installed
        raise Fail(f"the console needs Textual: pip install textual ({e}). To run headless instead: lattice serve")
    if a.tab not in (*TABS, *MOVED):
        raise Fail(f"no tab {a.tab} (there are: {', '.join(TABS)})")
    lt = _client(a, need_ns=False)
    service = lt.service()
    names = [n["name"] for n in service["namespaces"]]
    if not lt.ns or lt.ns == "-":
        first = service["config"]["default_namespace"]
        lt.ns = first if first in names else names[0] if names else "-"
    elif lt.ns not in names:
        raise Fail(f"no namespace {lt.ns}" + (f" (there are: {', '.join(names)})" if names else " (there are none yet)"))
    return run_tui(lt, by=a.by or _who(a), refresh=a.refresh, splash=not a.no_splash, namespaces=names, tab=a.tab)


def _err(msg: str) -> None:
    from rich.console import Console

    from .console import BAD
    Console(stderr=True, highlight=False, soft_wrap=True).print(f"[bold {BAD}]error:[/] {msg}")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
