"""The ``lattice`` command: run the service, and work with a running one from a terminal.

    lattice serve                                  # the service (a bare `lattice` does the same)
    lattice status                                 # what's in it
    lattice ontology check ontology.yaml           # try an ontology against the data before applying it
    lattice push records erp erp.csv --replace     # a source's full set
    lattice review                                 # settle suggested matches one at a time

Every command but ``serve`` and ``about`` talks to a running Lattice over its HTTP API, through
:class:`lattice.client.Lattice`: ``--url`` (``$LATTICE_URL``), ``--token`` (``$LATTICE_TOKEN``) and
``-n/--namespace`` (``$LATTICE_NAMESPACE``, or the only namespace there is). Reads take ``--json`` for the API's
own output.

Exit codes: 0 done, 1 something to look at (``ontology check`` found problems, a reference names no entity),
2 a usage error, an error from Lattice, or Lattice can't be reached.
"""
from __future__ import annotations

import argparse
import copy
import csv
import getpass
import io
import json
import os
import sys
import time

DEFAULT_URL = "http://localhost:8095"
RECORD_FIELDS = {"key", "kind", "name", "source", "observed_at"}
RELATION_FIELDS = {"key", "type", "from", "to", "source", "valid_from", "valid_to", "confidence"}


class Fail(Exception):
    """a message for the user, and the exit code"""

    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


# ---------------------------------------------------------------------------------------------- input files

def read_rows(path: str, kind: str, fmt: str | None = None) -> list[dict]:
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
            return [_csv_row(r, kind) for r in csv.DictReader(io.StringIO(text))]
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

def _console():
    from rich.console import Console
    return Console(highlight=False, soft_wrap=False)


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


def _entity_id(lt, ref: str) -> str:
    """an entity id or any reference (source:key, scheme=value) -> one entity id"""
    from .client import LatticeError
    try:
        return lt.entity(ref)["id"]
    except LatticeError as e:
        if e.status != 404:
            raise
    hits = lt.lookup_all(ref)
    if not hits:
        raise Fail(f"{ref} names no entity", 1)
    if len(hits) > 1:
        raise Fail(f"{ref} names {len(hits)} entities: {', '.join(hits)}", 1)
    return hits[0]


# ---------------------------------------------------------------------------------------------- commands

def cmd_serve(a) -> int:
    from .app import main as serve
    serve(config_path=a.config, host=a.host, port=a.port, data_dir=a.data_dir)
    return 0


def cmd_about(a) -> int:
    from .console import banner
    _console().print(banner())
    return 0


def cmd_status(a) -> int:
    lt = _client(a, need_ns=False)
    svc = lt.service()
    names = [a.namespace or os.environ.get("LATTICE_NAMESPACE")] if (a.namespace or os.environ.get("LATTICE_NAMESPACE")) else \
        [n["name"] for n in svc["namespaces"]]
    infos = []
    for n in names:
        c = copy.copy(lt)
        c.ns = n
        infos.append(c.info())
    if a.json:
        _dump({"url": lt.url, "version": svc["version"], "auth": svc["config"]["auth"], "namespaces": infos})
        return 0
    from .console import status_view
    _console().print(status_view(lt.url, svc, infos))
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
    if a.action == "show":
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
    if problems:
        con.print(f"\n[bold #f87171]{len(problems)} problem{'s' * (len(problems) != 1)}[/]")
        for p in problems:
            con.print(f"  [#f87171]•[/] {p}")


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


def cmd_find(a) -> int:
    lt = _client(a)
    res = lt.entities(kind=a.kind, q=a.query or None, limit=a.limit, source=a.source)
    if a.json:
        _dump(res)
        return 0
    from .console import entities_table
    _console().print(entities_table(res))
    return 0


def cmd_show(a) -> int:
    lt = _client(a)
    e = lt.entity(_entity_id(lt, a.ref))
    if a.json:
        _dump(e)
        return 0
    from .console import entity_view
    _console().print(entity_view(e))
    return 0


def cmd_neighbors(a) -> int:
    lt = _client(a)
    res = lt.neighbors(_entity_id(lt, a.ref), depth=a.depth, type=a.type, direction=a.direction)
    if a.json:
        _dump(res)
        return 0
    from .console import neighbors_view
    _console().print(neighbors_view(res))
    return 0


def cmd_suggestions(a) -> int:
    sugs = _client(a).suggestions(limit=a.limit)
    if a.json:
        _dump(sugs)
        return 0
    from .console import suggestions_table
    _console().print(suggestions_table(sugs))
    return 0


def cmd_decide(a) -> int:
    lt = _client(a)
    res = lt.decide(a.a, a.b, same=a.cmd == "same", by=_who(a), why=a.why or "")
    if a.json:
        _dump(res)
        return 0
    word = "one thing" if res["same"] else "different things"
    tail = f", now {res['entity']}" if res.get("entity") else ""
    _console().print(f"Decision {res['id']}: {res['a']} and {res['b']} are {word}{tail}.")
    return 0


def cmd_decisions(a) -> int:
    lt = _client(a)
    if a.action == "undo":
        res = lt.undecide(a.id)
        if a.json:
            _dump(res)
        else:
            _console().print(f"Decision {a.id} removed.")
        return 0
    ds = lt.decisions()
    if a.json:
        _dump(ds)
        return 0
    from .console import decisions_table
    _console().print(decisions_table(ds))
    return 0


def cmd_issues(a) -> int:
    issues = _client(a).issues()
    if a.json:
        _dump(issues)
        return 0
    from .console import issues_table
    _console().print(issues_table(issues))
    return 0


def cmd_events(a) -> int:
    lt = _client(a)
    con = _console()
    from .console import event_line
    since = a.since
    while True:
        evs = lt.events(since=since, limit=a.limit)
        for ev in evs:
            if a.json:
                print(json.dumps(ev, default=str), flush=True)      # JSON Lines, so --follow can be piped
            else:
                con.print(event_line(ev))
            since = ev["seq"]
        if not a.follow:
            if not evs and not a.json:
                con.print(f"[dim]No events after {a.since}.[/]")
            return 0
        if len(evs) < a.limit:
            time.sleep(a.interval)


# the answers `lattice review` takes, and what they mean
REVIEW_KEYS = {"s": "same", "d": "different", "k": "skip", "q": "quit"}


def _ask(prompt: str) -> str:
    return input(prompt)


def cmd_review(a) -> int:
    """Walk through the suggestions, best first: show both sides and the evidence, and record each answer."""
    lt = _client(a)
    con = _console()
    if not a.json and not sys.stdin.isatty() and _ask is _ASK_DEFAULT:
        raise Fail("review asks a question for each pair, so it needs a terminal. "
                   "Use `lattice suggestions` and `lattice same A B` / `lattice different A B` in scripts.")
    from .console import pair_view
    skipped: set = set()
    done = {"same": 0, "different": 0, "skip": 0}
    by = _who(a)
    while True:
        sugs = [s for s in lt.suggestions(limit=1000) if frozenset((s["a"], s["b"])) not in skipped and s["score"] >= a.min_score]
        if not sugs or (a.limit and sum(done.values()) >= a.limit):
            break
        s = sugs[0]
        ea, eb = lt.entity(s["a"]), lt.entity(s["b"])
        con.print(pair_view(s, ea, eb, f"{sum(done.values()) + 1} of {sum(done.values()) + len(sugs)}"))
        while True:
            ans = _ask("[s]ame thing  [d]ifferent  s[k]ip  [q]uit > ").strip().lower()[:1]
            if ans in REVIEW_KEYS:
                break
            con.print("[dim]s, d, k or q[/]")
        act = REVIEW_KEYS[ans]
        if act == "quit":
            break
        if act == "skip":
            skipped.add(frozenset((s["a"], s["b"])))
        else:
            res = lt.decide(s["a"], s["b"], same=act == "same", by=by, why=a.why or "lattice review")
            con.print(f"[dim]Decision {res['id']}:[/] " + (f"joined, now {res['entity']}" if res["same"] else "kept apart"))
        done[act] += 1
    left = len(lt.suggestions(limit=10 ** 4))
    con.print(f"\n{done['same']} joined, {done['different']} kept apart, {done['skip']} skipped. "
              + (f"{left} suggestion{'s' * (left != 1)} left." if left else "No suggestions left."))
    return 0


_ASK_DEFAULT = _ask


# ---------------------------------------------------------------------------------------------- parser

def _formatter():
    """rich-argparse help in the logo's colors, or plain argparse if it isn't installed"""
    try:
        from rich_argparse import RichHelpFormatter
    except ImportError:  # pragma: no cover
        return argparse.HelpFormatter
    from .console import DIM, RAMP
    RichHelpFormatter.styles.update({
        "argparse.args": RAMP[3], "argparse.groups": f"bold {RAMP[1]}", "argparse.metavar": RAMP[5],
        "argparse.prog": f"bold {RAMP[4]}", "argparse.help": "default", "argparse.text": "default",
        "argparse.syntax": f"bold {RAMP[6]}", "argparse.default": f"italic {DIM}",
    })
    RichHelpFormatter.group_name_formatter = str.title
    return RichHelpFormatter


def build_parser() -> argparse.ArgumentParser:
    from . import __version__
    fmt = _formatter()

    def connection(p, default):
        g = p.add_argument_group("connection")
        g.add_argument("--url", default=default, help=f"Lattice's address (default $LATTICE_URL, then {DEFAULT_URL})")
        g.add_argument("--token", default=default, help="API token for writes (default $LATTICE_TOKEN)")
        g.add_argument("-n", "--namespace", default=default, help="namespace (default $LATTICE_NAMESPACE, or the only one there is)")

    # the connection options work before the command or after it; after it, SUPPRESS keeps an unset one from
    # hiding a value given before
    conn = argparse.ArgumentParser(add_help=False)
    connection(conn, argparse.SUPPRESS)
    out = argparse.ArgumentParser(add_help=False)
    out.add_argument("--json", action="store_true", help="print the API's JSON instead of a table")

    ap = argparse.ArgumentParser(
        prog="lattice", formatter_class=fmt,
        description="Entity resolution and relationships: run the service, load sources, and review matches.",
        epilog="With no command, lattice runs the service. Run `lattice <command> --help` for a command's options.")
    ap.add_argument("-V", "--version", action="version", version=f"lattice {__version__}")
    connection(ap, None)
    sub = ap.add_subparsers(dest="cmd", metavar="<command>", title="commands")

    def add(name, help, parents=(), **kw):
        p = sub.add_parser(name, help=help, description=kw.pop("description", help), formatter_class=fmt,
                           parents=list(parents), **kw)
        return p

    p = add("serve", "run the service")
    p.add_argument("--config", help="config file (default $LATTICE_CONFIG, then /etc/lattice/config.yaml)")
    p.add_argument("--host", help="address to listen on (default 0.0.0.0)")
    p.add_argument("--port", type=int, help="port (default $PORT, then 8095)")
    p.add_argument("--data-dir", help="where the database lives (default $LATTICE_DATA_DIR, then /var/lib/lattice)")
    p.set_defaults(fn=cmd_serve)

    add("about", "show the banner and version").set_defaults(fn=cmd_about)

    p = add("status", "the service, and each namespace's counts", (conn, out))
    p.set_defaults(fn=cmd_status)

    p = add("ontology", "show, check or apply a namespace's ontology")
    osub = p.add_subparsers(dest="action", metavar="<action>", required=True)
    o = osub.add_parser("show", help="print the ontology as YAML", parents=[conn, out], formatter_class=fmt)
    o = osub.add_parser("check", parents=[conn, out], formatter_class=fmt,
                        help="try an ontology file on a copy of the namespace and report, without changing anything; "
                             "with no file, report on the current one. Exits 1 when it finds problems")
    o.add_argument("file", nargs="?", help="ontology YAML to try")
    o = osub.add_parser("apply", help="set the ontology from a YAML file (resolves the namespace again)", parents=[conn, out], formatter_class=fmt)
    o.add_argument("file")
    p.set_defaults(fn=cmd_ontology)

    p = add("push", "send a source's records or relations from a file")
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

    p = add("find", "search entities by name, kind or source", (conn, out))
    p.add_argument("query", nargs="?", help="text in the name")
    p.add_argument("--kind")
    p.add_argument("--source")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(fn=cmd_find)

    p = add("show", "one entity: values, conflicts, records and relations", (conn, out))
    p.add_argument("ref", help="an entity id, source:key, or scheme=value")
    p.set_defaults(fn=cmd_show)

    p = add("neighbors", "the entities around one, through its relations", (conn, out))
    p.add_argument("ref", help="an entity id, source:key, or scheme=value")
    p.add_argument("--depth", type=int, default=1)
    p.add_argument("--type", help="only this relation type")
    p.add_argument("--direction", choices=["both", "out", "in"], default="both")
    p.set_defaults(fn=cmd_neighbors)

    p = add("review", "settle suggested matches one at a time: same thing, different, or skip", (conn,))
    p.add_argument("--min-score", type=float, default=0.0, help="only pairs scoring at least this")
    p.add_argument("--limit", type=int, default=0, help="stop after this many answers")
    p.add_argument("--by", help="who is deciding (default: your user name)")
    p.add_argument("--why", help="a note stored with each decision (default: lattice review)")
    p.set_defaults(fn=cmd_review, json=False)

    p = add("suggestions", "pairs that may be one thing, with their evidence", (conn, out))
    p.add_argument("--limit", type=int, default=100)
    p.set_defaults(fn=cmd_suggestions)

    for verb, what in (("same", "decide that two things are one: they join"),
                       ("different", "decide that two things are never one: they stay apart")):
        p = add(verb, what, (conn, out))
        p.add_argument("a", help="an entity id, source:key, or scheme=value")
        p.add_argument("b", help="the other one")
        p.add_argument("--by", help="who decided (default: your user name)")
        p.add_argument("--why", help="a note stored with the decision")
        p.set_defaults(fn=cmd_decide)

    p = add("decisions", "list decisions, or undo one", (conn, out))
    p.add_argument("action", nargs="?", choices=["list", "undo"], default="list")
    p.add_argument("id", nargs="?", type=int, help="with undo: the decision's id")
    p.set_defaults(fn=cmd_decisions)

    add("issues", "refused joins and relations that point at nothing", (conn, out)).set_defaults(fn=cmd_issues)

    p = add("events", "the history: new, merged, split and retired ids", (conn, out))
    p.add_argument("--since", type=int, default=0, help="only events after this sequence number")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("-f", "--follow", action="store_true", help="keep printing new events as they happen")
    p.add_argument("--interval", type=float, default=5.0, help="with --follow, seconds between checks")
    p.set_defaults(fn=cmd_events)
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.cmd == "decisions" and a.action == "undo" and a.id is None:
        ap.error("decisions undo needs the decision's id")
    if not a.cmd:                 # a bare `lattice` runs the service, as it always has
        return cmd_serve(argparse.Namespace(config=None, host=None, port=None, data_dir=None))
    import requests

    from .client import LatticeError
    try:
        return a.fn(a)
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


def _err(msg: str) -> None:
    from rich.console import Console
    Console(stderr=True, highlight=False, soft_wrap=True).print(f"[bold #f87171]error:[/] {msg}")


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
