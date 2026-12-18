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
    have = [n["name"] for n in svc["namespaces"]]
    want = a.namespace or os.environ.get("LATTICE_NAMESPACE")
    missing = want if want and want not in have else None
    names = [want] if want and not missing else have
    infos = []
    for n in names:
        c = copy.copy(lt)
        c.ns = n
        infos.append(c.info())
    if a.json:
        _dump({"url": lt.url, "version": svc["version"], "auth": svc["config"]["auth"], "namespaces": infos,
               **({"missing": missing} if missing else {})})
        return 0
    from .console import status_view
    _console().print(status_view(lt.url, svc, infos, missing=missing, stale_hours=a.stale))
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
        elif a.yaml:
            print(lt.ontology_yaml(), end="")
        else:
            from .console import ontology_view
            con.print(ontology_view(lt.ontology(), lt.ontology_report(), lt.ns))
        return 0
    if a.action == "graph":
        rep = lt.ontology_report()
        if a.json:
            _dump({"ontology": rep["ontology"], "links": rep.get("links"), "kinds": rep.get("kinds")})
        else:
            from .console import schema_tree
            con.print(schema_tree(rep["ontology"], rep, lt.ns))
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
    res = lt.neighbors(_entity_id(lt, a.ref), depth=a.depth, type=a.type, direction=a.direction, at=a.at)
    if a.json:
        _dump(res)
        return 0
    from .console import neighbors_view
    _console().print(neighbors_view(res))
    return 0


def cmd_tree(a) -> int:
    lt = _client(a)
    ref = _entity_id(lt, a.ref) if a.ref else None
    res = lt.tree(ref, hierarchy=a.hierarchy, type=a.type, depth=a.depth, limit=a.limit, at=a.at)
    if a.json:
        _dump(res)
        return 0
    from .console import tree_view
    _console().print(tree_view(res))
    return 0


def cmd_path(a) -> int:
    lt = _client(a)
    res = lt.path(_entity_id(lt, a.ref), hierarchy=a.hierarchy, type=a.type, at=a.at)
    if a.json:
        _dump(res)
        return 0
    from .console import path_view
    _console().print(path_view(res))
    return 0


def cmd_hierarchies(a) -> int:
    lt = _client(a)
    if a.name:
        c = lt.hierarchy_check(a.name, limit=a.limit)
        if a.json:
            _dump(c)
        else:
            from .console import hierarchy_check_view
            _console().print(hierarchy_check_view(c))
        return 1 if c["total"] else 0
    hs = lt.hierarchies()
    if a.json:
        _dump(hs)
    else:
        from .console import hierarchies_view
        _console().print(hierarchies_view(hs))
    return 1 if any(h["problems"] for h in hs) else 0


def _queue_filters(a) -> dict:
    return {"kind": a.kind, "source": a.source, "identifier": a.identifier, "match": a.match, "band": a.band,
            "min_score": a.min_score or None, "max_score": a.max_score}


def cmd_queue(a) -> int:
    lt = _client(a)
    if a.changes:
        from .console import queue_change_line
        con, since = _console(), a.since
        while True:
            cs = lt.queue_changes(since=since, limit=500)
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
            if len(cs) < 500:
                time.sleep(a.interval)
    q = lt.queue(**_queue_filters(a), sort=a.sort, limit=a.limit, offset=a.offset)
    if a.json:
        _dump(q)
        return 0
    from .console import queue_view
    q["offset"] = a.offset
    _console().print(queue_view(q, {**_queue_filters(a)}))
    return 0


def cmd_tui(a) -> int:
    try:
        from .tui import run
    except ImportError as e:  # textual isn't installed
        raise Fail(f"the terminal UI needs Textual: pip install 'lattice[tui]' ({e})")
    return run(_client(a), a)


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
    if a.action == "import":
        return cmd_decisions_import(argparse.Namespace(**{**vars(a), "file": a.arg}))
    if a.action == "undo":
        res = lt.undecide(int(a.arg))
        if a.json:
            _dump(res)
        else:
            _console().print(f"Decision {a.arg} removed." + (
                f" It was an automatic join, so the pair is now recorded as different (decision {res['replaced_by']}), "
                "or the next resolve would join it again." if res.get("replaced_by") else ""))
        return 0
    ds = lt.decisions()
    if a.json:
        _dump(ds)
        return 0
    from .console import decisions_table
    _console().print(decisions_table(ds))
    return 0


def cmd_scoring(a) -> int:
    lt = _client(a)
    m = lt.scoring()
    if a.json:
        _dump(m)
        return 0
    from .console import scoring_view
    _console().print(scoring_view(m, lt.ns))
    return 0


def cmd_issues(a) -> int:
    issues = _client(a).issues(types=[t for v in a.type or [] for t in v.split(",") if t] or None)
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
        con.print(_warn(f"{len(unsure)} more fit the rule but aren't each other's clear best match: left for `lattice review`."))
    if a.dry_run:
        con.print(f"Dry run: {len(clear)} pair{'s' * (len(clear) != 1)} would be joined. Run it again without --dry-run to join them.")
        return 0
    res = lt.decide_many([{"a": s["a"], "b": s["b"], "same": True} for s in clear], by=_who(a), why=a.why or "lattice accept")
    left = len(lt.suggestions(limit=10 ** 4))
    con.print(f"Joined {len(res['ids'])} pair{'s' * (len(res['ids']) != 1)} (decisions {res['ids'][0]} to {res['ids'][-1]}), "
              f"now {res['resolve']['entities']} entities. "
              + (f"{left} suggestion{'s' * (left != 1)} left." if left else "No suggestions left."))
    return 0


def _ask(prompt: str) -> str:
    return input(prompt)


_ASK_DEFAULT = _ask


def _pair(a, b) -> frozenset:
    return frozenset((a, b))


def _value_choices(e: dict, field: str) -> list[tuple]:
    """an entity's conflicting values for one field -> [(value, [sources])], in the order the sources gave them"""
    out: dict = {}
    for c in (e.get("conflicts") or {}).get(field) or []:
        out.setdefault(json.dumps(c["value"], sort_keys=True, default=str), (c["value"], []))[1].append(c["source"])
    return list(out.values())


def _current(e: dict, field: str):
    return e.get(field) if field in ("name", "kind") else (e.get("attributes") or {}).get(field)


def pick_values(lt, con, eid: str, fields: list[str], by: str, before: dict | None = None) -> dict:
    """After a join: for each field the two sides disagreed on, show the values and let the person pick the one
    that wins. Enter keeps the one the ontology's priorities chose. -> {field: the override it replaced, or None}
    for each one set, which is what undoing it puts back."""
    e = lt.entity(eid)
    chosen = {}
    for f in fields:
        opts = _value_choices(e, f)
        if len(opts) < 2:
            continue
        now = _current(e, f)
        con.print(f"  [bold]{f}[/]  " + "   ".join(f"[bold]{i}[/] {v} [dim]({', '.join(srcs)})[/]" for i, (v, srcs) in enumerate(opts, 1)))
        while True:
            ans = _ask(f"  which {f} wins? 1-{len(opts)}, or Enter to keep {now!s} > ").strip()
            if not ans:
                break
            if ans.isdigit() and 1 <= int(ans) <= len(opts):
                chosen[f] = opts[int(ans) - 1][0]
                break
            con.print(f"  [dim]a number from 1 to {len(opts)}, or Enter[/]")
    if chosen:
        lt.set_overrides(eid, chosen, by=by)
        con.print("  [dim]set by hand:[/] " + ", ".join(f"{k} = {v}" for k, v in chosen.items()))
    before = (e.get("overrides") or {}) if before is None else before     # the entity's own, from before the join
    return {k: before[k]["value"] if k in before else None for k in chosen}


def _differing(a: dict, b: dict) -> list[str]:
    """the fields both sides have, with different values: the ones a join leaves in conflict"""
    out = [f for f in ("name",) if a.get(f) and b.get(f) and a[f] != b[f]]
    aa, ba = a.get("attributes") or {}, b.get("attributes") or {}
    return out + sorted(k for k in set(aa) & set(ba) if aa[k] != ba[k])


def _undo(lt, con, stack: list) -> dict | None:
    if not stack:
        con.print("[dim]Nothing to undo in this review.[/]")
        return None
    last = stack.pop()
    if last.get("overrides"):
        try:
            lt.set_overrides(last["entity"], last["overrides"], by=last["by"])     # what was there before
        except Exception:  # the entity is gone; its overrides went with it
            pass
    lt.undecide(last["decision"])
    con.print(f"[dim]Undid decision {last['decision']}.[/]")
    return last


def _last_chance(lt, con, stack: list) -> dict | None:
    """at the end of a review, a chance to undo the last answer before leaving"""
    if not stack:
        return None
    while True:
        ans = _ask("That's all. [u]ndo the last answer, or [q]uit > ").strip().lower()[:1]
        if ans == "u":
            return _undo(lt, con, stack)
        if ans in ("q", ""):
            return None


def cmd_review(a) -> int:
    lt = _client(a)
    if not sys.stdin.isatty() and _ask is _ASK_DEFAULT:
        raise Fail("review asks a question for each pair, so it needs a terminal. "
                   "Use `lattice suggestions` and `lattice same A B` / `lattice different A B` in scripts.")
    return review_joins(lt, a) if a.joins else review_pairs(lt, a)


def review_pairs(lt, a) -> int:
    """Walk through the suggestions, best first: show both sides and the evidence, and record each answer."""
    con = _console()
    from .console import pair_view
    skipped: set = set()
    stack: list = []                     # this review's decisions, for [u]ndo
    done = {"same": 0, "different": 0, "skip": 0}
    by = _who(a)
    sort = "uncertain" if a.uncertain else a.sort        # --uncertain: the hard cases first, nearest an even chance
    while True:
        sugs = [s for s in lt.queue(**_queue_filters(a), sort=sort, limit=len(skipped) + 200)["items"]
                if _pair(s["a"], s["b"]) not in skipped]
        if not sugs or (a.limit and sum(done.values()) >= a.limit):
            last = _last_chance(lt, con, stack)
            if last:
                done[last["act"]] -= 1
                continue
            break
        s = sugs[0]
        ea, eb = lt.entity(s["a"]), lt.entity(s["b"])
        left = lt.queue(**_queue_filters(a), limit=0)["total"] - len(skipped)
        con.print(pair_view(s, ea, eb, f"{sum(done.values()) + 1} of {sum(done.values()) + left}"))
        while True:
            ans = _ask("[s]ame thing  [d]ifferent  s[k]ip  [u]ndo  [q]uit > ").strip().lower()[:1]
            if ans in ("s", "d", "k", "q"):
                break
            if ans == "u":
                last = _undo(lt, con, stack)
                if last:
                    done[last["act"]] -= 1
                    ans = "again"
                    break
                continue
            con.print("[dim]s, d, k, u or q[/]")
        if ans == "again":
            continue
        if ans == "q":
            break
        if ans == "k":
            skipped.add(_pair(s["a"], s["b"]))
            done["skip"] += 1
            continue
        same = ans == "s"
        res = lt.decide(s["a"], s["b"], same=same, by=by, why=a.why or "lattice review")
        entry = {"decision": res["id"], "act": "same" if same else "different", "by": by}
        if same:
            con.print(f"[dim]Decision {res['id']}:[/] joined, now {res['entity']}")
            if a.pick:
                own = next((x.get("overrides") or {} for x in (ea, eb) if x["id"] == res["entity"]), {})
                entry["entity"], entry["overrides"] = res["entity"], pick_values(lt, con, res["entity"], _differing(ea, eb), by, own)
        else:
            con.print(f"[dim]Decision {res['id']}:[/] kept apart")
        stack.append(entry)
        done[entry["act"]] += 1
    left = lt.queue(limit=0)["open"]
    con.print(f"\n{done['same']} joined, {done['different']} kept apart, {done['skip']} skipped. "
              + (f"{left} suggestion{'s' * (left != 1)} left." if left else "No suggestions left."))
    return 0


def _join_candidates(lt, a) -> list[dict]:
    """entities of more than one record, where the sources disagree first (most conflicts first)"""
    es = [e for e in lt.entities(kind=a.kind, source=a.source, limit=100000)["entities"] if e.get("records", 0) > 1]
    if not a.all:
        es = [e for e in es if e.get("conflicts")]
    return sorted(es, key=lambda e: (-len(e.get("conflicts") or []), -len(e.get("sources") or []), e.get("name") or ""))


def review_joins(lt, a) -> int:
    """Walk through joined entities whose sources disagree: keep each together, or split a record off."""
    con = _console()
    from .console import join_view
    seen: set = set()
    stack: list = []
    done = {"kept": 0, "split": 0}
    by = _who(a)
    while True:
        cands = [e for e in _join_candidates(lt, a) if e["id"] not in seen]
        if not cands or (a.limit and sum(done.values()) >= a.limit):
            last = _last_chance(lt, con, stack)
            if last:
                done["split"] -= 1
                seen.discard(last["entity"])
                continue
            break
        e = lt.entity(cands[0]["id"])
        members = e.get("members") or []
        con.print(join_view(e, f"{sum(done.values()) + 1} of {sum(done.values()) + len(cands)}"))
        while True:
            ans = _ask("[k]eep together  [x N] split record N off  [u]ndo  [q]uit > ").strip().lower()
            if ans[:1] in ("k", "q"):
                break
            if ans[:1] == "x":
                n = ans[1:].strip()
                if n.isdigit() and 1 <= int(n) <= len(members):
                    break
                con.print(f"[dim]x and a record number from 1 to {len(members)}, such as x 2[/]")
                continue
            if ans[:1] == "u":                  # undoes the last split (keeping one together records nothing)
                last = _undo(lt, con, stack)
                if last:
                    done["split"] -= 1
                    seen.discard(last["entity"])
                    ans = "again"
                    break
                continue
            con.print("[dim]k, x N, u or q[/]")
        if ans == "again":
            continue
        if ans[:1] == "q":
            break
        seen.add(e["id"])
        if ans[:1] == "k":
            done["kept"] += 1
            continue
        rec = members[int(ans[1:].strip()) - 1]
        res = split(lt, e, rec["ref"], by, a.why or "lattice review --joins")
        con.print(f"[dim]Decision {res['id']}:[/] {rec['ref']} split off" + (f", now {res['entity']}" if res.get("entity") else ""))
        stack.append({"decision": res["id"], "entity": e["id"], "by": by})
        done["split"] += 1
    con.print(f"\n{done['kept']} kept together, {done['split']} split.")
    return 0


def split(lt, e: dict, ref: str, by: str, why: str) -> dict:
    """split one record off an entity: a "different" decision between it and another of the entity's records,
    which (like the page's "Not this thing") keeps it apart from the whole entity"""
    members = [m["ref"] for m in e.get("members") or []]
    if ref not in members:
        raise Fail(f"{ref} isn't one of {e['id']}'s records: {', '.join(members)}", 1)
    if len(members) < 2:
        raise Fail(f"{e['id']} has only one record: there's nothing to split it from", 1)
    other = next(m for m in members if m != ref)
    res = lt.decide(ref, other, same=False, by=by, why=why)
    res["entity"] = lt.lookup(ref)
    return res


def cmd_split(a) -> int:
    lt = _client(a)
    e = lt.entity(_entity_id(lt, a.ref))
    res = split(lt, e, a.record, _who(a), a.why or "split from the command line")
    if a.json:
        _dump(res)
        return 0
    _console().print(f"Decision {res['id']}: {a.record} split off {e['id']}" + (f", now {res['entity']}." if res.get("entity") else "."))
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
    lt = _client(a)
    try:
        with open(a.file) as f:
            doc = json.load(f)
    except OSError as e:
        raise Fail(f"can't read {a.file}: {e.strerror}")
    except ValueError as e:
        raise Fail(f"{a.file}: not valid JSON: {e}")
    if not isinstance(doc, dict) or "records" not in doc:
        raise Fail(f"{a.file} isn't a Lattice export (from `lattice export`). To load a source, use `lattice push records`.")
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
        con = _console()
        con.print(f"{made} decision{'s' * (made != 1)} recorded" + (f", {len(failed)} failed:" if failed else "."))
        for f in failed:
            con.print(f"  [#f87171]row {f['row']}[/] {f['a']} / {f['b']}: {f['error']}")
    return 1 if failed else 0


def cmd_set(a) -> int:
    """set values on an entity by hand (overrides), or clear them"""
    lt = _client(a)
    eid = _entity_id(lt, a.ref)
    fields = {}
    for kv in a.values:
        if "=" not in kv:
            raise Fail(f"{kv}: use field=value")
        k, v = kv.split("=", 1)
        fields[k.strip()] = _parse_value(v)
    for k in a.clear or []:
        fields[k] = None
    if not fields:
        raise Fail("nothing to set: give field=value, or --clear field")
    e = lt.set_overrides(eid, fields, by=_who(a))
    if a.json:
        _dump(e)
        return 0
    from .console import entity_view
    _console().print(entity_view(e))
    return 0


def _parse_value(v: str):
    """a value from the command line: JSON when it parses as a number, true/false, null, a list or a mapping;
    otherwise the text as given"""
    try:
        x = json.loads(v)
    except ValueError:
        return v
    return x if not isinstance(x, str) else v


def cmd_delete(a) -> int:
    lt = _client(a)
    if a.what == "record":
        src, _, key = a.target.partition(":")
        if not key:
            raise Fail(f"{a.target}: a record is source:key")
        res = lt.delete_record(src, key)
    else:
        if not a.target.isdigit():
            raise Fail(f"{a.target}: a relation's id is a number (see `lattice show`)")
        res = lt.delete_relation(int(a.target))
    if a.json:
        _dump(res)
    else:
        _console().print(f"Deleted {a.what} {a.target}." + ("" if a.what == "relation" else
                         " Its source will send it again on its next sync unless it's gone there too."))
    return 0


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

    p = add("status", "the service, each namespace's counts, and when each source last synced", (conn, out))
    p.add_argument("--stale", type=float, default=24.0, metavar="HOURS",
                   help="mark a source that hasn't synced for this many hours (default 24)")
    p.set_defaults(fn=cmd_status)

    p = add("ontology", "show, check or apply a namespace's ontology")
    osub = p.add_subparsers(dest="action", metavar="<action>", required=True)
    o = osub.add_parser("show", help="the ontology, drawn: kinds, relations, identifiers, hierarchies and rules, with what the data uses",
                        parents=[conn, out], formatter_class=fmt)
    o.add_argument("--yaml", action="store_true", help="print the YAML document instead")
    o = osub.add_parser("graph", help="the schema as trees: each hierarchy's kinds, and how every kind connects, with counts",
                        parents=[conn, out], formatter_class=fmt)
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
    p.add_argument("--at", metavar="DATE", help="only relations valid then (ISO date)")
    p.set_defaults(fn=cmd_neighbors)

    def hier_args(p):
        p.add_argument("-H", "--hierarchy", metavar="NAME", help="which hierarchy (default: the only one the ontology declares)")
        p.add_argument("--type", metavar="TYPE", help="or any relation types, child to parent, comma-separated (part_of)")
        p.add_argument("--at", metavar="DATE", help="the tree as it was then (ISO date; default now)")

    p = add("tree", "what sits under a thing in a hierarchy, as a tree", (conn, out),
            description="What sits under a thing in a hierarchy, as a tree: children sorted by kind and name, the rest "
                        "counted (\"… 22 more tags\"). With no ref, from the top of the hierarchy.")
    p.add_argument("ref", nargs="?", help="an entity id, source:key, or scheme=value (default: the hierarchy's tops)")
    hier_args(p)
    p.add_argument("--depth", type=int, default=2, help="levels down (default 2)")
    p.add_argument("--limit", type=int, default=25, help="children shown under each thing (default 25)")
    p.set_defaults(fn=cmd_tree)

    p = add("path", "where a thing sits: its parents up to the top of a hierarchy", (conn, out))
    p.add_argument("ref", help="an entity id, source:key, or scheme=value")
    hier_args(p)
    p.set_defaults(fn=cmd_path)

    p = add("hierarchies", "each hierarchy's size and broken rules; with a name, its problems. Exits 1 when a rule is broken",
            (conn, out))
    p.add_argument("name", nargs="?", help="one hierarchy, to list its problems")
    p.add_argument("--limit", type=int, default=100, help="with a name, problems listed (default 100)")
    p.set_defaults(fn=cmd_hierarchies)

    def queue_args(p, score=True):
        g = p.add_argument_group("queue filters")
        g.add_argument("--kind", help="only pairs of this kind (a side with no kind, such as a mention, counts)")
        g.add_argument("--source", help="only pairs with a record from this source on either side")
        g.add_argument("--identifier", metavar="SCHEME", help="only pairs suggested by this identifier")
        g.add_argument("--match", choices=["same", "similar"], help="only pairs whose evidence is an equal value, or a close one")
        g.add_argument("--band", choices=["high", "medium", "low"], help="only this confidence band (high ≥ 0.9, medium ≥ 0.7)")
        if score:
            g.add_argument("--min-score", type=float, default=0.0, help="only pairs scoring at least this")
        g.add_argument("--max-score", type=float, help="only pairs scoring at most this")
        g.add_argument("--sort", choices=["score", "uncertain", "impact", "oldest"], default="score",
                       help="score: surest first (default); uncertain: nearest an even chance; impact: most records and "
                            "relations at stake; oldest: longest open")

    p = add("queue", "the review queue: open suggestions, filtered and in priority order, with how it splits", (conn, out),
            description="The review queue: open suggestions, filtered and in priority order, a page at a time, with "
                        "counts by confidence band, kind, identifier and source. --changes lists pairs as they open and "
                        "close, for a work system to follow (who works the queue, and by when, is its business).")
    queue_args(p)
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--changes", action="store_true", help="pairs that opened or closed, oldest first, instead of the queue")
    p.add_argument("--since", type=int, default=0, help="with --changes: only after this sequence number")
    p.add_argument("-f", "--follow", action="store_true", help="with --changes: keep printing them as they happen")
    p.add_argument("--interval", type=float, default=5.0, help="with --follow, seconds between checks")
    p.set_defaults(fn=cmd_queue)

    p = add("tui", "the full-screen terminal UI: browse the ontology, trees and neighbors, and clear the review queue",
            (conn,), description="A full-screen, keyboard-driven terminal UI: the review queue with single-key "
                                 "answers (s same, d different, k skip, u undo), the hierarchy tree, an entity's "
                                 "neighbors and the ontology. Press ? inside for every key.")
    p.add_argument("--by", help="who is deciding (default: your user name)")
    p.set_defaults(fn=cmd_tui, json=False)

    p = add("review", "settle suggested matches one at a time: same thing, different, or skip", (conn,),
            description="Settle suggested matches one at a time: same thing, different, skip, or undo the last answer. "
                        "With --joins, check entities whose sources disagree instead, and split off records that "
                        "don't belong.")
    p.add_argument("--joins", action="store_true", help="review joined entities whose sources disagree, instead of suggestions")
    p.add_argument("--all", action="store_true", help="with --joins, every entity of more than one record, not just those with conflicts")
    queue_args(p, score=False)
    p.add_argument("--no-pick", dest="pick", action="store_false",
                   help="after a join, don't ask which value wins where the two sides disagree")
    p.add_argument("--uncertain", action="store_true",
                   help="hardest first: the pairs whose score is nearest 0.5 (most useful with probabilistic scoring)")
    p.add_argument("--min-score", type=float, default=0.0, help="only pairs scoring at least this")
    p.add_argument("--limit", type=int, default=0, help="stop after this many answers")
    p.add_argument("--by", help="who is deciding (default: your user name)")
    p.add_argument("--why", help="a note stored with each decision (default: lattice review)")
    p.set_defaults(fn=cmd_review, json=False)

    p = add("accept", "answer \"same thing\" for every suggestion that fits a rule, at once", (conn, out),
            description="Answer \"same thing\" for every suggestion that fits a rule, at once, and resolve once. "
                        "Rules combine: --source ner --kind tag joins each mention to the one tag it was matched to. "
                        "A pair is joined only when it is one side's single best match and the other side's best: several mentions can join one tag, but a mention with two equally good matches is left for review. "
                        "Use --dry-run first; each answer is an ordinary decision, so `lattice decisions undo` "
                        "takes one back.")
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

    p = add("split", "split a record off an entity it doesn't belong to", (conn, out))
    p.add_argument("ref", help="the entity: its id, source:key, or scheme=value")
    p.add_argument("record", help="the record to split off, as source:key")
    p.add_argument("--by", help="who decided (default: your user name)")
    p.add_argument("--why", help="a note stored with the decision")
    p.set_defaults(fn=cmd_split)

    p = add("decisions", "list decisions, undo one, or import them from a file", (conn, out),
            description="List decisions, undo one by id, or import them from a file (CSV, JSON or JSON Lines with "
                        "a, b and same, and optionally by and why), such as an old system's alias list.")
    p.add_argument("action", nargs="?", choices=["list", "undo", "import"], default="list")
    p.add_argument("arg", nargs="?", help="undo: the decision's id; import: the file")
    p.add_argument("--format", choices=["json", "jsonl", "yaml", "csv"], help="with import: the file's format (default: from its extension)")
    p.add_argument("--by", help="with import: who decided, where a row doesn't say (default: your user name)")
    p.add_argument("--why", help="with import: a note, where a row doesn't have one")
    p.set_defaults(fn=cmd_decisions)

    p = add("set", "set an entity's values by hand, overriding every source", (conn, out))
    p.add_argument("ref", help="an entity id, source:key, or scheme=value")
    p.add_argument("values", nargs="*", metavar="field=value", help="values to set (JSON numbers, true/false and lists are kept as such)")
    p.add_argument("--clear", action="append", metavar="FIELD", help="remove an override, so the sources' value is back (repeatable)")
    p.add_argument("--by", help="who set it (default: your user name)")
    p.set_defaults(fn=cmd_set)

    p = add("delete", "delete one record or relation", (conn, out),
            description="Delete one record (source:key) or relation (its id). A source that still has it sends it "
                        "again on its next sync: fix it there for good.")
    p.add_argument("what", choices=["record", "relation"])
    p.add_argument("target", help="source:key, or the relation's id")
    p.set_defaults(fn=cmd_delete)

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

    p = add("import", "load a Lattice export into an empty namespace, keeping its ids", (conn, out))
    p.add_argument("file", help="a file from `lattice export` (json)")
    p.set_defaults(fn=cmd_import)

    add("scoring", "the probabilistic model's weights: what each identifier's agreement is worth", (conn, out)).set_defaults(fn=cmd_scoring)

    p = add("issues", "refused joins, relations that point at nothing, and broken hierarchy rules", (conn, out))
    p.add_argument("--type", action="append", metavar="TYPE", help="only refused, dangling or hierarchy (repeatable, or comma-separated)")
    p.set_defaults(fn=cmd_issues)

    p = add("events", "the history: new, merged, split and retired ids", (conn, out))
    p.add_argument("--since", type=int, default=0, help="only events after this sequence number")
    p.add_argument("--limit", type=int, default=500)
    p.add_argument("--type", action="append", metavar="TYPE", help="only mint, merge, split or retire (repeatable, or comma-separated)")
    p.add_argument("--entity", metavar="REF", help="only events about this entity (an id, former id, source:key or scheme=value)")
    p.add_argument("-f", "--follow", action="store_true", help="keep printing new events as they happen")
    p.add_argument("--interval", type=float, default=5.0, help="with --follow, seconds between checks")
    p.set_defaults(fn=cmd_events)
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    ap = build_parser()
    a = ap.parse_args(argv)
    if a.cmd == "decisions" and a.action == "undo" and not (a.arg or "").isdigit():
        ap.error("decisions undo needs the decision's id")
    if a.cmd == "decisions" and a.action == "import" and not a.arg:
        ap.error("decisions import needs a file")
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
