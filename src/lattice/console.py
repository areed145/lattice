"""Terminal presentation for the ``lattice`` command: the banner, and the tables and panels its subcommands print.

Built on `rich <https://github.com/Textualize/rich>`_ and `pyfiglet <https://github.com/pwaller/pyfiglet>`_.
Colors follow the logo's Steel to violet ramp: the figlet title steps down it one line at a time, beside a
truss L drawn in box characters with its corner node in the strongest color.

rich drops color when stdout is not a terminal or ``NO_COLOR`` is set, and :func:`print_banner` prints nothing
at all off a terminal, so container logs stay clean.

Every view takes the API's JSON as it comes back, so ``--json`` and the tables always show the same thing.
"""
from __future__ import annotations

import sys
import time

from rich import box
from rich.console import Console, Group
from rich.padding import Padding
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

# The same ramp as assets/src/make_logo.py: brushed steel, through cornflower blue, to violet.
RAMP = ["#dbe4ee", "#b4c3d3", "#8aa6c4", "#5b8fe0", "#4f74f0", "#6d5ff0", "#9b7bf7"]
INK = "#e5e7eb"
DIM = "#6b7280"

# The logo's truss L: chords, rungs and a zigzag brace, with the corner node (◉) as the hub.
TRUSS = [
    "●───●",
    "│ ╲ │",
    "●───●",
    "│ ╱ │",
    "●───●───●───●",
    "│ ╲ │ ╱ │ ╲ │",
    "◉───●───●───●",
]


def _ramp_at(i: int, j: int) -> str:
    """The ramp color for row i, column j of the truss: steel at the top left, violet at the bottom right."""
    width, height = max(map(len, TRUSS)), len(TRUSS)
    t = 0.5 * i / (height - 1) + 0.5 * j / (width - 1)
    return RAMP[round(t * (len(RAMP) - 1))]


def truss() -> Text:
    out = Text()
    for i, line in enumerate(TRUSS):
        for j, ch in enumerate(line):
            if ch == "◉":
                out.append(ch, style=f"bold {RAMP[-1]}")
            else:
                out.append(ch, style=("bold " if ch == "●" else "") + _ramp_at(i, j))
        if i < len(TRUSS) - 1:
            out.append("\n")
    return out


def _title_lines() -> list[str]:
    try:
        import pyfiglet

        art = pyfiglet.figlet_format("LATTICE", font="ansi_shadow", width=200)
    except Exception:  # pyfiglet missing or font not found: plain fallback
        return ["L A T T I C E"]
    return [ln.rstrip() for ln in art.splitlines() if ln.strip()]


def title() -> Text:
    lines = _title_lines()
    out = Text()
    for i, line in enumerate(lines):
        out.append(line, style=f"bold {RAMP[min(i + 1, len(RAMP) - 1)]}")
        if i < len(lines) - 1:
            out.append("\n")
    return out


def banner(subtitle: bool = True) -> Group:
    """The title block: truss L, LATTICE lettering and a one-line description."""
    from . import __version__

    head = Table.grid(padding=(0, 3))
    head.add_column(vertical="middle")
    head.add_column(vertical="middle")
    head.add_row(truss(), title())
    parts: list = [Padding(head, (1, 0, 0, 1))]
    if subtitle:
        sub = Text.assemble(("  ", ""), ("Entity resolution and relationships", f"bold {INK}"),
                            (f"  ·  v{__version__}", DIM), "\n  ",
                            ("records · identifiers · entities · relations · any domain", DIM))
        parts.append(Padding(sub, (0, 0, 1, 1)))
    return Group(*parts)


def print_banner(console: Console | None = None) -> None:
    """Print the banner when stdout is a terminal; do nothing otherwise."""
    con = console or Console(highlight=False)
    if console is None and not sys.stdout.isatty():
        return
    con.print(banner())


# ---------------------------------------------------------------------------------------------- views

ACCENT = RAMP[4]
GOOD, WARN, BAD = "#4ade80", "#f5b642", "#f87171"


# columns that may wrap; every other column keeps to one line
WRAP = {"name", "sources", "detail", "evidence", "why", "a", "b", "identifiers", "label", "with"}


def _table(*cols: str, title: str | None = None) -> Table:
    t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {RAMP[2]}", title=title, title_justify="left",
              title_style=f"bold {INK}", pad_edge=False)
    for c in cols:
        if c in WRAP:
            t.add_column(c, overflow="fold", ratio=1, min_width=10)
        else:
            t.add_column(c, no_wrap=True)
    return t


def _when(ts) -> str:
    if not ts:
        return ""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts)))


def _count(n, warn=False) -> Text:
    return Text(str(n), style=(WARN if warn and n else ""))


def status_view(url: str, svc: dict, infos: list[dict]) -> Group:
    auth = svc.get("config", {}).get("auth")
    head = Text.assemble(("Lattice ", f"bold {INK}"), (f"v{svc.get('version', '?')}", DIM), ("  at  ", DIM), (url, ACCENT),
                         ("   writes ", DIM), ("need a token" if auth else "open to anyone", GOOD if auth else WARN))
    t = _table("namespace", "entities", "records", "relations", "sources", "suggestions", "issues")
    for i in infos:
        t.add_row(Text(i["name"], style=f"bold {ACCENT}"), str(i["entities"]),
                  str(i["records"]), str(i["relations"]), ", ".join(s["source"] for s in i.get("sources", [])),
                  _count(i["suggestions"], True), _count(i["issues"], True))
    if not infos:
        return Group(head, Text("No namespaces yet: apply an ontology or push records to create one.", style=DIM))
    return Group(head, Text(""), t)


def push_view(what: str, source: str, res: dict) -> Text:
    out = Text.assemble((f"{source}", f"bold {ACCENT}"), (f" {what}: ", DIM))
    parts = [(k, res[k]) for k in ("added", "updated", "unchanged", "written", "removed") if k in res]
    out.append(", ".join(f"{v} {k}" for k, v in parts))
    r = res.get("resolve")
    if isinstance(r, dict):
        out.append(f"  ·  {r.get('entities', 0)} entities, {r.get('changed', 0)} changed", style=DIM)
    return out


def entities_table(res: dict) -> Group:
    t = _table("id", "kind", "name", "sources", "records")
    for e in res["entities"]:
        name = Text(e.get("name") or "")
        if e.get("conflicts"):
            name.append(" ●", style=WARN)
        t.add_row(Text(e["id"], style=ACCENT), e.get("kind") or "", name, ", ".join(e.get("sources") or []), str(e.get("records", "")))
    foot = Text(f"{len(res['entities'])} of {res.get('total', len(res['entities']))}", style=DIM)
    if any(e.get("conflicts") for e in res["entities"]):
        foot.append("   ● sources disagree on a value", style=WARN)
    return Group(t, foot)


def _kv(rows: dict) -> Table:
    t = Table.grid(padding=(0, 2))
    t.add_column(style=DIM)
    t.add_column()
    for k, v in rows.items():
        t.add_row(k, v if isinstance(v, Text) else Text(str(v)))
    return t


def entity_view(e: dict) -> Group:
    head = Text.assemble((e.get("name") or e["id"], f"bold {INK}"), ("  ", ""), (e["id"], ACCENT), ("  ", ""), (e.get("kind") or "", DIM))
    parts: list = [head]
    if e.get("requested") and e["requested"] != e["id"]:
        parts.append(Text(f"{e['requested']} merged into this entity", style=DIM))
    attrs = dict(e.get("attributes") or {})
    conflicts = e.get("conflicts") or {}
    overrides = e.get("overrides") or {}
    if attrs or conflicts:
        rows = {}
        for k, v in attrs.items():
            cell = Text(str(v))
            if k in overrides:
                cell.append("  (set by hand)", style=DIM)
            if k in conflicts:
                cell.append("  ● " + "; ".join(f"{c['source']}: {c['value']}" for c in conflicts[k]), style=WARN)
            rows[k] = cell
        parts += [Text(""), _kv(rows)]
    t = _table("record", "name", "identifiers", title="Records")
    for m in e.get("members") or []:
        t.add_row(Text(m["ref"], style=ACCENT), m.get("name") or "", ", ".join(f"{s}={v.strip()}" for s, v in m.get("identifiers") or []))
    parts += [Text(""), t]
    rels = e.get("relations") or []
    if rels:
        dated = any(x.get("valid_from") or x.get("valid_to") for x in rels)
        r = _table("id", "relation", "with", *(("valid",) if dated else ()), title=f"Relations ({e.get('relations_total', len(rels))})")
        for x in rels:
            out = x.get("from_entity") == e["id"]
            other = (x.get("to_name") or x.get("to_entity") or x.get("to")) if out else (x.get("from_name") or x.get("from_entity") or x.get("from"))
            when = " to ".join(v for v in (x.get("valid_from"), x.get("valid_to")) if v)
            r.add_row(str(x["id"]), ("→ " if out else "← ") + x["type"], other or "", *((when,) if dated else ()))
        parts += [r]
    if e.get("former_ids"):
        parts.append(Text("Former ids: " + ", ".join(e["former_ids"]), style=DIM))
    return Group(*parts)


def neighbors_view(res: dict) -> Group:
    names = {x["id"]: x.get("name") or x["id"] for x in res["entities"]}
    t = _table("depth", "id", "kind", "name")
    for x in sorted(res["entities"], key=lambda x: (x.get("depth", 0), x.get("name") or "")):
        t.add_row(str(x.get("depth", "")), Text(x["id"], style=ACCENT), x.get("kind") or "", x.get("name") or "")
    r = _table("relation", "from", "to")
    for x in res.get("relations") or []:
        r.add_row(x["type"], names.get(x.get("from_entity"), x.get("from")), names.get(x.get("to_entity"), x.get("to")))
    return Group(t, r)


def _evidence(reason: dict) -> str:
    v = reason.get("value")
    if reason.get("match") == "similar" and isinstance(v, list):
        return f"{reason['identifier']}: {v[0]!r} ~ {v[1]!r} ({reason.get('ratio', 0):.0%} alike)"
    return f"{reason['identifier']}: {v!r} on both"


def weights_text(s: dict) -> Text:
    """a probabilistic suggestion's evidence, strongest first: green for, red against"""
    out = Text()
    for i, e in enumerate(s.get("evidence") or []):
        if i:
            out.append("  ")
        out.append(f"{e['identifier']} {e['level']} ")
        out.append(f"{e['weight']:+.1f}", style=GOOD if e["weight"] > 0 else BAD)
    return out


def suggestions_table(sugs: list[dict]) -> Group:
    if not sugs:
        return Group(Text("No suggestions: nothing is waiting for a decision.", style=DIM))
    t = _table("score", "a", "b", "evidence")
    for s in sugs:
        ev = Text("\n".join(_evidence(r) for r in s["reasons"]))
        if s.get("evidence"):
            ev.append("\n")
            ev.append_text(weights_text(s))
        t.add_row(f"{s['score']:.2f}", Text.assemble((s.get("a_name") or "", INK), "\n", (s["a"], ACCENT)),
                  Text.assemble((s.get("b_name") or "", INK), "\n", (s["b"], ACCENT)), ev)
    return Group(t, Text(f"{len(sugs)} suggestion{'s' * (len(sugs) != 1)}. Settle them with `lattice review`.", style=DIM))


def pair_view(s: dict, a: dict, b: dict, pos: str = "") -> Panel:
    """one suggestion, both sides next to each other, for `lattice review`"""
    hot = {(r["identifier"], x) for r in s["reasons"] for x in (r["value"] if isinstance(r["value"], list) else [r["value"]])}
    t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {INK}", pad_edge=False, expand=True)
    t.add_column("", style=DIM, no_wrap=True)
    t.add_column(Text.assemble((a.get("name") or a["id"], f"bold {INK}"), "\n", (a["id"], ACCENT)), ratio=1)
    t.add_column(Text.assemble((b.get("name") or b["id"], f"bold {INK}"), "\n", (b["id"], ACCENT)), ratio=1)
    t.add_row("kind", a.get("kind") or "", b.get("kind") or "")
    t.add_row("sources", ", ".join(a.get("sources") or []), ", ".join(b.get("sources") or []))

    def ids(e):
        seen, out = set(), Text()
        for m in e.get("members") or []:
            for sch, v in m.get("identifiers") or []:
                if (sch, v.strip()) in seen:
                    continue
                seen.add((sch, v.strip()))
                lit = any(sch == h[0] for h in hot)
                out.append(("\n" if out else "") + f"{sch}={v.strip()}", style=f"bold {GOOD}" if lit else "")
        return out
    t.add_row("identifiers", ids(a), ids(b))
    for k in sorted(set(a.get("attributes") or {}) | set(b.get("attributes") or {})):
        va, vb = (a.get("attributes") or {}).get(k), (b.get("attributes") or {}).get(k)
        diff = va is not None and vb is not None and va != vb
        t.add_row(k, Text("" if va is None else str(va), style=WARN if diff else ""), Text("" if vb is None else str(vb), style=WARN if diff else ""))
    t.add_row("records", "\n".join(m["ref"] for m in a.get("members") or []), "\n".join(m["ref"] for m in b.get("members") or []))
    ev = Text.assemble(("Evidence  ", DIM), "; ".join(_evidence(r) for r in s["reasons"]))
    if s.get("evidence"):
        ev.append("\n")
        ev.append_text(Text.assemble(("Weights   ", DIM), weights_text(s)))
    label = f"match probability {s['score']:.0%}" if s.get("model") == "probabilistic" else f"score {s['score']:.2f}"
    title = Text.assemble(("Same thing? ", f"bold {INK}"), (label, ACCENT), (f"   {pos}" if pos else "", DIM))
    return Panel(Group(t, ev), title=title, title_align="left", border_style=RAMP[3], padding=(0, 1))


def decisions_table(ds: list[dict]) -> Group:
    if not ds:
        return Group(Text("No decisions yet.", style=DIM))
    t = _table("id", "decision", "a", "b", "by", "why", "when")
    for d in reversed(ds):
        t.add_row(str(d["id"]), Text("same" if d["same"] else "different", style=GOOD if d["same"] else BAD), d["a"], d["b"],
                  d.get("by") or "", d.get("why") or "", _when(d.get("at")))
    return Group(t, Text("Newest first. `lattice decisions undo ID` takes one back.", style=DIM))


def issues_table(issues: list[dict]) -> Group:
    if not issues:
        return Group(Text("No issues.", style=DIM))
    t = _table("issue", "detail")
    for i in issues:
        if i.get("type") == "refused":
            ident = i.get("identifier") or ["", ""]
            t.add_row(Text("not joined", style=WARN), f"{i['a']} and {i['b']} share {ident[0]}={ident[1]}, but {i.get('why', '')}")
        elif i.get("type") == "dangling":
            t.add_row(Text("relation end not found", style=WARN), f"relation {i['relation']} ({i.get('rel_type', '')}): {i.get('ref', '')} names no single entity")
        else:
            t.add_row(Text(str(i.get("type", "issue")), style=WARN), ", ".join(f"{k}={v}" for k, v in i.items() if k != "type"))
    return Group(t, Text(f"{len(issues)} issue{'s' * (len(issues) != 1)}. Fix them in the source that sent them; the next sync clears them.", style=DIM))


EVENT_STYLE = {"mint": GOOD, "merge": ACCENT, "split": WARN, "retire": DIM}


def event_line(ev: dict) -> Text:
    out = Text.assemble((f"{ev['seq']:>6}  ", DIM), (_when(ev.get("at")) + "  ", DIM),
                        (f"{ev['type']:<7}", EVENT_STYLE.get(ev["type"], INK)), " ", (ev.get("id") or "", ACCENT))
    extra = {k: v for k, v in ev.items() if k not in ("seq", "at", "type", "id")}
    if "into" in extra:
        out.append(f" into {extra.pop('into')}")
    if "from" in extra:
        f = extra.pop("from")
        out.append(" from " + (", ".join(f) if isinstance(f, list) else str(f)))
    if extra:
        out.append("  " + ", ".join(f"{k}={v}" for k, v in extra.items()), style=DIM)
    return out


def report_view(rep: dict, title: str = "Ontology report") -> Group:
    parts: list = []
    for section, unit in (("kinds", "entities"), ("relations", "relations"), ("identifiers", "records")):
        rows = rep.get(section) or {}
        if not rows:
            continue
        t = _table(section[:-1] if section != "identifiers" else "identifier", unit, *(("match",) if section == "identifiers" else ()), "declared",
                   title=section.capitalize())
        for k, v in rows.items():
            dec = Text("yes", style=GOOD) if v["declared"] else Text("not declared", style=BAD)
            t.add_row(k or "(none)", str(v[unit]), *((v.get("match", ""),) if section == "identifiers" else ()), dec)
        parts.append(t)
    bad = rep.get("disallowed_relations") or []
    if bad:
        t = _table("relation", "type", "from kind", "to kind", title="Relations the ontology doesn't allow")
        for x in bad:
            t.add_row(str(x["id"]), x["type"], x["from_kind"] or "", x["to_kind"] or "")
        parts.append(t)
    return Group(Text(title, style=f"bold {INK}"), *parts)


def join_view(e: dict, pos: str = "") -> Panel:
    """one joined entity and its records, numbered, with the values its sources disagree on, for `lattice review --joins`"""
    conflicts = e.get("conflicts") or {}
    fields = [f for f in conflicts if f not in ("name", "kind")][:4]
    t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {INK}", pad_edge=False, expand=True)
    t.add_column("#", style=f"bold {ACCENT}", no_wrap=True)
    t.add_column("record", no_wrap=True)
    t.add_column("name", ratio=1)
    t.add_column("identifiers", ratio=2)
    for f in fields:
        t.add_column(f, ratio=1, style=WARN)
    for i, m in enumerate(e.get("members") or [], 1):
        attrs = m.get("attributes") or {}
        t.add_row(str(i), Text(m["ref"], style=ACCENT), Text(m.get("name") or "", style=WARN if "name" in conflicts else ""),
                  ", ".join(f"{s}={v.strip()}" for s, v in m.get("identifiers") or []),
                  *("" if attrs.get(f) is None else str(attrs[f]) for f in fields))
    note = Text("Sources disagree on " + ", ".join(conflicts) + "." if conflicts else "The sources agree on every value.", style=DIM)
    title = Text.assemble(("Right join? ", f"bold {INK}"), (e.get("name") or e["id"], INK), ("  ", ""), (e["id"], ACCENT),
                          (f"  {e.get('kind') or ''}", DIM), (f"   {pos}" if pos else "", DIM))
    return Panel(Group(t, note), title=title, title_align="left", border_style=RAMP[3], padding=(0, 1))


def scoring_view(m: dict, ns: str) -> Group:
    if m.get("model") != "probabilistic":
        return Group(Text(f"{ns} scores suggestions by rules. Set scoring: {{model: probabilistic}} in its ontology to "
                          "score each pair on all its evidence.", style=DIM))
    head = Text.assemble(("Probabilistic scoring", f"bold {INK}"), (f"  {ns}", ACCENT),
                         (f"   prior {m['prior']:.3f} · {m['pairs']} candidate pairs · {m['labeled']} decisions learned from · "
                          f"{m['random_pairs']} random pairs", DIM))
    t = _table("identifier", "level", "m (same thing)", "u (not)", "weight")
    last = None
    for w in m["weights"]:
        t.add_row(w["identifier"] if w["identifier"] != last else "", w["level"], f"{w['m']:.4f}", f"{w['u']:.4f}",
                  Text(f"{w['weight']:+.2f}", style=GOOD if w["weight"] > 0 else BAD))
        last = w["identifier"]
    tail = Text(f"Pairs below {m.get('suggest_above')} aren't suggested. " +
                (f"Pairs at {m['auto_join']} or above are joined automatically." if m.get("auto_join") else "Nothing is joined automatically."),
                style=DIM)
    return Group(head, t, tail)
