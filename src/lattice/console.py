"""Terminal presentation for the ``lattice`` command: the banner, and the tables and panels the console draws
and the scripting commands print.

Built on `rich <https://github.com/Textualize/rich>`_ and `pyfiglet <https://github.com/pwaller/pyfiglet>`_.
The banner is the logo's plotting board: chalk nodes joined by grease-pencil lines on a violet grid, a violet hub,
a yellow link pill and a violet lamp, beside the LATTICE lettering in the wordmark's steel to violet gradient.
Brand colors appear only there. Everything else, here and in the console, uses the shared areed145 dark tokens.

rich drops color when stdout is not a terminal or ``NO_COLOR`` is set, and :func:`print_banner` prints nothing
at all off a terminal, so container logs stay clean.

Every view takes the API's JSON as it comes back, so ``--json``, the console and the tables always show the same
thing.
"""
from __future__ import annotations

import sys
import time

from rich import box
from rich.console import Console, Group
from rich.padding import Padding
from rich.panel import Panel
from rich.style import Style
from rich.table import Table
from rich.text import Text

# ---------------------------------------------------------------------------------------------- colors

# The shared areed145 dark tokens: every surface, line, text, accent and status color on screen.
CANVAS, PANEL, LINE = "#111217", "#181b1f", "#2c2f35"
INK, DIM = "#f3f1ee", "#9fa1ab"                   # text and muted text
ACCENT, ACCENT_SOFT = "#36e8ff", "#163237"        # the one accent, and the cursor row behind it
GOOD, WARN, BAD = "#4ade80", "#fbbf24", "#f87171"
# The shared chart order, for data colored by category (a kind with no color of its own in the ontology).
CHART = ["#36e8ff", "#f17aa6", "#4fc28e", "#fb923c", "#b392f0", "#fbbf24"]

# Brand colors: the banner only. The wordmark's gradient (docs/stylesheets/brand.css) and the logo's own colors.
TITLE_RAMP = ["#dbe4ee", "#b4c3d3", "#8aa6c4", "#5b8fe0", "#6d5ff0", "#9b7bf7"]
MARK_COLORS = {
    "g": "#4a3d78",                               # the board's violet grid
    "c": "#f4ecd0",                               # chalk: nodes and the lines between them
    "h": "bold #9b7bf7",                          # the violet hub
    "y": "bold #ffcf3a",                          # the yellow link pill: two records ringed as one
    "l": "bold #a98bff",                          # the violet lamp
}

# ---------------------------------------------------------------------------------------------- the line of choices

def choice(key: str, says: str, *options: tuple[str, bool, str], quiet: bool = False) -> Text:
    """a key on the line of choices and what it does. options: what each says, whether it is the one chosen, and what a tap on
    it does. quiet: there is nothing for it to act on just now"""
    now = next((i for i, (_, on, _) in enumerate(options) if on), -1)
    tap = options[(now + 1) % len(options)][2]            # on the key itself: what the key does, which is the one after what is chosen
    badge = Style.parse(f"{INK} on {LINE}" if quiet else f"bold {CANVAS} on {ACCENT}") + Style(meta={"tap": tap} if tap else None)      # not a link, whose color would replace its own
    line = Text.assemble((f" {key} ", badge), (f" {says} " if says else "", DIM))
    for i, (name, on, tap) in enumerate(options):
        style = Style.parse(f"bold {ACCENT}" if on else DIM if quiet else INK) + Style(meta={"@click": tap} if tap else None)
        line.append(" · " if i else " ", style=DIM)
        line.append(name, style=style)
    return line


def choice_lines(choices: list[Text], width: int) -> Text:
    """as many beside each other as fit, never one cut in two"""
    lines: list[Text] = []
    for c in choices:
        if lines and lines[-1].cell_len + 3 + c.cell_len <= width:
            lines[-1] = Text.assemble(lines[-1], "   ", c)
        else:
            lines.append(c)
    return Text("\n").join(lines)


# ---------------------------------------------------------------------------------------------- the banner

# The logo's plotting board, seven lines tall. Each character of MARK takes the color its letter in PAINT names.
MARK = [
    "─┼───┼───┼───┼───┼─",
    " │ ○⣀│   │  (○━○)│ ",
    " │ ⢸⠈⠑⠦⣄ │ ⡠⠊│   │ ",
    " │ ⢸ │  ⢙●⠮⠤⠤⠤⠤○ │ ",
    " │ ⢸ ⢀⡤⠖⠉│   ⡠⠊  │ ",
    " │ ○⠾⠥⠤⠤⠤⠤⠤○⠊│   ● ",
    "─┼───┼───┼───┼───┼─",
]
PAINT = [
    "ggggggggggggggggggg",
    " g ccg   g  yyyyyg ",
    " g ccccc g ccg   g ",
    " g c g  chcccccc g ",
    " g c ccccg   cc  g ",
    " g ccccccccccg   l ",
    "ggggggggggggggggggg",
]


def mark() -> Text:
    out = Text()
    for i, (line, paint) in enumerate(zip(MARK, PAINT)):
        for ch, key in zip(line, paint):
            out.append(ch, style=MARK_COLORS.get(key, ""))
        if i < len(MARK) - 1:
            out.append("\n")
    return out


def _title_lines(width: int = 100) -> list[str]:
    try:
        import pyfiglet

        art = pyfiglet.figlet_format("LATTICE", font="ansi_shadow" if width >= 64 else "calvin_s", width=200)
    except Exception:  # pyfiglet missing or font not found: plain fallback
        return ["L A T T I C E"]
    return [ln.rstrip() for ln in art.splitlines() if ln.strip()]


def title(width: int = 100) -> Text:
    lines = _title_lines(width)
    out = Text()
    for i, line in enumerate(lines):
        out.append(line, style=f"bold {TITLE_RAMP[min(i, len(TITLE_RAMP) - 1)]}")
        if i < len(lines) - 1:
            out.append("\n")
    return out


def banner(subtitle: bool = True, width: int = 100) -> Group:
    """The title block: the plotting board, LATTICE lettering beside it (or below it, where both don't fit) and a
    one-line description."""
    from . import __version__

    if width < 90:
        parts: list = [Padding(Group(mark(), Text(""), title(width)), (1, 0, 0, 1))]
    else:
        head = Table.grid(padding=(0, 3))
        head.add_column(vertical="middle")
        head.add_column(vertical="middle")
        head.add_row(mark(), title())
        parts = [Padding(head, (1, 0, 0, 1))]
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


# columns that may wrap; every other column keeps to one line
WRAP = {"name", "sources", "detail", "evidence", "why", "a", "b", "identifiers", "label", "with", "records", "rules",
        "which source wins", "description", "one side", "the other"}


def _table(*cols: str, title: str | None = None) -> Table:
    t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {INK}", title=title, title_justify="left",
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


def _ago(ts, now: float | None = None) -> str:
    """seconds since an epoch time, as a person says it: just now, 5 min ago, 3 h ago, 2 days ago"""
    if not ts:
        return "never"
    d = max(0, (now or time.time()) - float(ts))
    if d < 60:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400 * 2:
        return f"{int(d // 3600)} h ago"
    return f"{int(d // 86400)} days ago"


def _change_counts(c: dict) -> str:
    """{"added": 2, "updated": 0, "unchanged": 95, "removed": 1} -> '+2 -1 (95 unchanged)'; '' when unknown"""
    if not c:
        return ""
    moved = [f"+{c['added']}" if c.get("added") else "", f"~{c['updated']}" if c.get("updated") else "", f"{c['ended']} ended" if c.get("ended") else "",
             f"-{c['removed']}" if c.get("removed") else ""]
    moved = " ".join(x for x in moved if x)
    return moved or "no change"


def attention(infos: list[dict], here: str, stale_hours: float = 24.0, now: float | None = None) -> list[tuple[str, Text]]:
    """What needs a person, worst first: sources that stopped, issues and suggestions, by namespace. Each comes with the page to
    open for it, when that is one of ``here``, the open namespace. Empty when nothing does."""
    now = now or time.time()
    out: list[tuple[str, Text]] = []
    for i in infos:
        out += [("", Text(f"source {s['source']} in {i['name']} last synced {_ago(s['last_sync'], now)}", style=WARN))
                for s in i.get("sources", []) if s.get("last_sync")   # one that only ever sends changes has no sync to miss
                and now - max(s["last_sync"], s.get("last_update") or 0) > stale_hours * 3600]
    for what, one, more in (("issues", "issue", "issues"), ("suggestions", "suggestion to settle", "suggestions to settle")):
        out += [(what if i["name"] == here else "", Text(f"{i[what]:,} {one if i[what] == 1 else more} in {i['name']}", style=WARN))
                for i in infos if i.get(what)]
    return out


def looks(todo: list[tuple[str, Text]]) -> Group:
    """What needs a person, a line each. One that a tab has is a link to it, in a link's own color."""
    out = [Text("Needs a look", style=f"bold {INK}")]
    for name, says in todo:
        go = Style(meta={"@click": f"app.look({name!r})"}) if name else Style.parse(str(says.style))
        out.append(Text.assemble(("● ", str(says.style)), (says.plain, go)))
    return Group(*out, *([] if todo else [Text("nothing", style=GOOD)]))


def sources_table(i: dict, stale_hours: float | None = None, now: float | None = None, narrow: bool = False) -> Table:
    """one namespace's sources: what each holds, when it last synced and what that sync changed (not on a phone)"""
    cols = ("source", "last sync") if narrow else (
        "source", "records", "relations", "last sync", "records changed", "relations changed")
    t = _table(*cols, title=f"Sources in {i['name']}")
    now = now or time.time()
    for s in i.get("sources", []):
        old = stale_hours is not None and (not s.get("last_sync") or now - s["last_sync"] > stale_hours * 3600)
        lc = s.get("last_counts") or {}
        name = Text(s["source"], style=f"bold {ACCENT}")
        synced = Text(_ago(s.get("last_sync"), now) + ("  stale" if old else ""), style=WARN if old else "")
        if narrow:
            t.add_row(name, synced)
            continue
        t.add_row(name, str(s.get("records", 0)), str(s.get("relations", 0)), synced,
                  _change_counts(lc.get("records") or {}), _change_counts(lc.get("relations") or {}))
    return t


def status_view(url: str, svc: dict, infos: list[dict], missing: str | None = None, stale_hours: float | None = None,
                narrow: bool = False) -> Group:
    auth = svc.get("config", {}).get("auth")
    head = Text.assemble(("Lattice ", f"bold {INK}"), (f"v{svc.get('version', '?')}", DIM), ("  at  ", DIM), (url, ACCENT),
                         ("   writes ", DIM), ("need a token" if auth else "open to anyone", GOOD if auth else WARN))
    parts: list = [head]
    if missing:
        parts += [Text(""), Text(f"No namespace {missing} yet: `lattice ontology apply` or a first sync creates it.", style=WARN)]
    if not infos:
        if not missing:
            parts.append(Text("No namespaces yet: apply an ontology or sync a source to create one.", style=DIM))
        return Group(*parts)
    if narrow:                                    # a phone: each namespace on lines of its own
        for i in infos:
            parts += [Text(""), Text(i["name"], style=f"bold {ACCENT}"),
                      Text(f"{i['entities']:,} entities · {i['records']:,} records · {i['relations']:,} relations"),
                      Text.assemble(_count(i["suggestions"], True), " suggestions · ", _count(i["issues"], True), " issues")]
        if len(infos) == 1 and infos[0].get("sources"):
            parts += [Text(""), sources_table(infos[0], stale_hours, narrow=True)]
        return Group(*parts)
    t = _table("namespace", "entities", "records", "relations", "sources", "suggestions", "issues")
    for i in infos:
        t.add_row(Text(i["name"], style=f"bold {ACCENT}"), str(i["entities"]),
                  str(i["records"]), str(i["relations"]), ", ".join(s["source"] for s in i.get("sources", [])),
                  _count(i["suggestions"], True), _count(i["issues"], True))
    parts += [Text(""), t]
    if len(infos) == 1 and infos[0].get("sources"):
        parts += [Text(""), sources_table(infos[0], stale_hours)]
    return Group(*parts)


def push_view(what: str, source: str, res: dict) -> Text:
    out = Text.assemble((f"{source}", f"bold {ACCENT}"), (f" {what}: ", DIM))
    keys = ("added", "updated", "unchanged", "removed") if "added" in res else ("written", "removed")
    parts = [(k, res[k]) for k in keys if k in res]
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
    if e.get("interfaces"):
        parts.append(Text("has " + ", ".join(e["interfaces"]), style=DIM))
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
        sourced = len({x.get("source") for x in rels}) > 1        # why the same relation can be there twice
        r = _table("id", "relation", "with", *(("source",) if sourced else ()), *(("valid",) if dated else ()), title=f"Relations ({e.get('relations_total', len(rels))})")
        for x in rels:
            out = x.get("from_entity") == e["id"]
            other = (x.get("to_name") or x.get("to_entity") or x.get("to")) if out else (x.get("from_name") or x.get("from_entity") or x.get("from"))
            when = " to ".join(v for v in (x.get("valid_from"), x.get("valid_to")) if v)
            r.add_row(str(x["id"]), ("→ " if out else "← ") + x["type"], other or "",
                      *((x.get("source") or "",) if sourced else ()), *((when,) if dated else ()))
        parts += [r]
    if e.get("former_ids"):
        parts.append(Text("Former ids: " + ", ".join(e["former_ids"]), style=DIM))
    return Group(*parts)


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


def suggestions_table(sugs: list[dict], footer: bool = True) -> Group:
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
    if not footer:
        return Group(t)
    return Group(t, Text(f"{len(sugs)} suggestion{'s' * (len(sugs) != 1)}. Settle them in the console's Review tab, "
                         "or with `lattice accept` and a rule.", style=DIM))


def accept_table(sugs: list[dict]) -> Table:
    """pairs a rule would join, one line each"""
    t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {INK}", pad_edge=False)
    t.add_column("score", no_wrap=True, min_width=5)
    for c in ("one side", "kind", "the other", "kind "):
        t.add_column(c, no_wrap=True, overflow="ellipsis", max_width=10 if c.startswith("kind") else 28)
    t.add_column("evidence", no_wrap=True, overflow="ellipsis", min_width=18)

    def why(r):
        return f"{r['identifier']} " + ("equal" if r.get("match") == "same" else f"{round((r.get('ratio') or 0) * 100)}% alike")
    for s in sugs:
        t.add_row(f"{s['score']:.2f}", Text(s.get("a_name") or s["a"], style=INK), Text(s.get("a_kind") or "—", style=DIM),
                  Text(s.get("b_name") or s["b"], style=INK), Text(s.get("b_kind") or "—", style=DIM),
                  Text("; ".join(why(r) for r in s["reasons"]), style=DIM))
    return t


def pair_view(s: dict, a: dict, b: dict, pos: str = "") -> Panel:
    """one suggestion, both sides next to each other, for the console's Review tab"""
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
    return Panel(Group(t, ev), title=title, title_align="left", border_style=LINE, padding=(0, 1))


def split_rows(ds: list[dict]) -> list[dict]:
    """decisions as people made them: a split, stored as one decision for each record it is about, is one row (its
    ``id`` is the split's, its ``rest`` the records it was split off)"""
    out: list[dict] = []
    splits: dict[int, dict] = {}
    for d in ds:
        sid = d.get("split")
        if sid is None:
            out.append(d)
        elif sid in splits:
            splits[sid]["rest"].append(d["b"])
        else:
            splits[sid] = {**d, "id": sid, "rest": [d["b"]]}
            out.append(splits[sid])
    return out


def decision_words(d: dict) -> tuple[str, str, str]:
    """a row of split_rows -> what was decided, its style, and the other side"""
    rest = d.get("rest")
    if rest:
        return "split off", BAD, rest[0] if len(rest) == 1 else f"{rest[0]} and {len(rest) - 1} more"
    return ("same", GOOD, d["b"]) if d["same"] else ("different", BAD, d["b"])


def decisions_table(ds: list[dict]) -> Group:
    if not ds:
        return Group(Text("No decisions yet.", style=DIM))
    t = _table("id", "decision", "a", "b", "by", "why", "when")
    for d in reversed(split_rows(ds)):
        word, style, other = decision_words(d)
        t.add_row(str(d["id"]), Text(word, style=style), d["a"], other,
                  d.get("by") or "", d.get("why") or "", _when(d.get("at")))
    return Group(t, Text("Newest first. z takes the highlighted one back.", style=DIM))


def issues_table(issues: list[dict]) -> Group:
    if not issues:
        return Group(Text("No issues.", style=DIM))
    t = _table("issue", "detail")
    for i in issues:
        if i.get("type") == "refused":
            ident = i.get("identifier") or ["", ""]
            t.add_row(Text("not joined", style=WARN), f"{i['a']} and {i['b']} share {ident[0]}={ident[1]}, but {i.get('why', '')}")
        elif i.get("type") == "hierarchy":
            t.add_row(Text(f"{i.get('hierarchy')}: {RULE_WORDS.get(i.get('rule'), i.get('rule'))}", style=WARN),
                      f"{i.get('name') or i.get('entity')} ({i.get('kind') or 'no kind'}, {i.get('entity')}): {i.get('detail', '')}")
        elif i.get("type") == "dangling":
            t.add_row(Text("relation end not found", style=WARN), f"relation {i['relation']} ({i.get('rel_type', '')}): {i.get('ref', '')} names no single entity")
        else:
            t.add_row(Text(str(i.get("type", "issue")), style=WARN), ", ".join(f"{k}={v}" for k, v in i.items() if k != "type"))
    return Group(t, Text(f"{len(issues)} issue{'s' * (len(issues) != 1)}. Fix them in the source that sent them; the next sync clears them.", style=DIM))


EVENT_STYLE = {"mint": GOOD, "merge": ACCENT, "split": WARN, "retire": DIM}


def cause_text(c: dict | None) -> str:
    """what led to an event, in words"""
    if not c:
        return ""
    w = c.get("what")
    by = f" by {c['by']}" if c.get("by") else ""
    if w == "sync":
        src = c.get("sources") or []
        return f"sync of {', '.join(src)}" if len(src) <= 3 else f"sync of {len(src)} sources"
    if w == "records":
        return f"records from {c.get('source') or '?'}"
    if w == "decision":
        return f"decision {c.get('decision')} ({'same' if c.get('same') else 'different'}){by}"
    if w == "decisions":
        return f"{c.get('count')} decisions{by}"
    if w == "split":
        return f"decision {c.get('decision')} ({c.get('record')} split off){by}"
    if w == "undo":
        return f"decision {c.get('decision')} undone"
    if w == "override":
        return f"set {', '.join(c.get('fields') or [])}{by}"
    if w == "edit":
        return f"edit {c.get('edit')}{by}" + (f": {c['why']}" if c.get("why") else "")
    if w == "edit undone":
        return f"edit {c.get('edit')} taken back{by}"
    if w == "delete":
        return f"{c.get('record')} deleted"
    if w == "auto_join":
        return "automatic join"
    if w == "resolve":
        return "resolve" + (f": {c['note']}" if c.get("note") else "")
    return str(w or "")


def _fit(s: str, n: int) -> str:
    s = s or ""
    return s if len(s) <= n else s[:n - 1] + "…"


def event_line(ev: dict, seq: bool = True) -> Text:
    """one event: when, what, which id, what it is, and why (print it with no_wrap=True to keep it to a line)"""
    out = Text()
    if seq:
        when = ""
        if ev.get("at"):
            at = time.localtime(float(ev["at"]))
            when = time.strftime("%H:%M" if at[:3] == time.localtime()[:3] else "%b %d", at)
        out.append(f"{ev['seq']:>5}  {when:<6} ", style=DIM)
    out.append(f"{ev['type']:<6}", style=EVENT_STYLE.get(ev["type"], INK))
    out.append(f" {ev.get('id') or '':<13}", style=ACCENT)
    out.append(f" {_fit(ev.get('kind') or '', 9):<9}", style=DIM)
    out.append(f" {_fit(ev.get('name') or '', 26):<26}", style=INK)
    t = ev["type"]
    if t == "merge":
        out.append(f" → {ev.get('into')}")
    elif t == "split" and ev.get("from"):
        f = ev["from"]
        out.append(" split from " + (", ".join(f) if isinstance(f, list) else str(f)))
    elif t == "mint" and ev.get("returned"):
        out.append(" is back", style=INK)
    c = cause_text(ev.get("cause"))
    if c:
        out.append(f" ← {c}", style=INK)
    if t in ("retire", "mint") and ev.get("records"):
        n = ev.get("record_count") or len(ev["records"])
        out.append(f"  {ev['records'][0]}" + (f" and {n - 1} more" if n > 1 else "") + (" left" if t == "retire" else ""), style=DIM)
    return out


def changes_table(evs: list[dict]) -> Table:
    """ids that would move, for a dry run: new ids are new-1, new-2, ..."""
    t = _table("change", "id", "kind", "name", "records")
    for ev in evs:
        recs = ev.get("records") or []
        n = ev.get("record_count") or len(recs)
        what = Text(ev["type"], style=EVENT_STYLE.get(ev["type"], INK))
        name = ev.get("name") or ""
        if ev["type"] == "merge":
            name += f" → {ev.get('into')}"
        elif ev["type"] == "split" and ev.get("from"):
            name += " ← " + ", ".join(ev["from"] if isinstance(ev["from"], list) else [str(ev["from"])])
        tail = (recs[0] if recs else "") + (f" and {n - 1} more" if n > 1 else "") + (" left" if ev["type"] == "retire" and recs else "")
        t.add_row(what, Text(ev.get("id") or "", style=ACCENT), Text(ev.get("kind") or "", style=DIM), name,
                  Text(tail, style=DIM, no_wrap=True, overflow="ellipsis"))
    return t


def sync_view(res: dict, title: str = "") -> Group:
    """what a sync did, or (dry run) would do: each source's changes, then the ids that move"""
    dry = res.get("dry_run")
    t = _table("source", "records", "relations", title=title or ("Dry run: nothing was changed" if dry else None))
    for src, one in (res.get("sources") or {}).items():
        def cell(c):
            if not c:
                return Text("left alone", style=DIM)
            txt = _change_counts(c)
            return Text(f"{txt}  ({c.get('unchanged', 0)} unchanged)" if txt != "no change" else txt,
                        style=INK if txt != "no change" else DIM)
        t.add_row(Text(src, style=f"bold {ACCENT}"), cell(one.get("records")), cell(one.get("relations")))
    parts = [t]
    if dry:
        ent, ev = res.get("entities") or {}, res.get("events") or {}
        words = ", ".join(f"{n} {k}" for k, n in sorted(ev.items())) or "no ids move"
        parts.append(Text.assemble(("Entities ", DIM), (f"{ent.get('now', 0)} → {ent.get('after', 0)}", f"bold {INK}"),
                                   ("   ", ""), (words, INK)))
        rf = res.get("refused") or {}
        if isinstance(rf, dict) and rf.get("after", 0) != rf.get("now", 0):
            parts.append(Text(f"Refused joins {rf.get('now', 0)} → {rf.get('after', 0)}", style=WARN))
        for w in res.get("warnings") or []:
            parts.append(Text("! " + w, style=WARN))
        order = {"merge": 0, "split": 1, "retire": 2, "mint": 3}
        changes = sorted(res.get("changes") or [], key=lambda e: order.get(e["type"], 4))
        if changes:
            parts += [Text(""), changes_table(changes[:12])]
            if len(changes) > 12:
                parts.append(Text(f"… {len(changes) - 12} more (--json lists them all)", style=DIM))
    else:
        r = res.get("resolve")
        if isinstance(r, dict):
            ev = ", ".join(f"{n} {k}" for k, n in sorted((r.get("events") or {}).items())) or "no ids moved"
            parts.append(Text.assemble(("Resolved: ", DIM), (f"{r.get('entities', 0)} entities", f"bold {INK}"),
                                       (f", {ev}, {r.get('issues', 0)} refused", DIM)))
        else:
            parts.append(Text("Nothing changed, so nothing to resolve.", style=DIM))
    return Group(*parts)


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
    """one joined entity and its records, numbered, with the values its sources disagree on, for the console's Things tab"""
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
    return Panel(Group(t, note), title=title, title_align="left", border_style=LINE, padding=(0, 1))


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


# ---------------------------------------------------------------------------------------------- the graph and the ontology

from rich.tree import Tree  # noqa: E402

KIND_FALLBACK = CHART


def kind_color(kind: str, info: dict | None = None) -> str:
    """a kind's color: the ontology's, or a steady one picked from its name"""
    c = ((info or {}).get(kind) or {}).get("color")
    if c:
        return c
    if not kind:
        return DIM
    return KIND_FALLBACK[sum(map(ord, kind)) % len(KIND_FALLBACK)]


def swatch(kind: str, info: dict | None = None) -> Text:
    return Text("■ ", style=kind_color(kind, info))


def node_label(n: dict, info: dict | None = None, show_id: bool = True) -> Text:
    """one thing on a line: a swatch in its kind's color, its name, its kind and its id"""
    out = swatch(n.get("kind") or "", info)
    out.append(n.get("name") or n["id"], style=f"bold {INK}")
    if n.get("kind"):
        out.append(f"  {n['kind']}", style=kind_color(n["kind"], info))
    if show_id:
        out.append(f"  {n['id']}", style=DIM)
    return out


def _plural(n: int, word: str) -> str:
    if n == 1 or not word:
        return f"{n} {word or 'more'}".strip()
    return f"{n} {word}{'es' if word.endswith(('s', 'x', 'ch', 'sh')) else 's'}"


def _more(n: dict) -> str:
    """the children a tree node didn't show, counted by kind: '22 more tags, 3 more systems'"""
    shown: dict = {}
    for c in n.get("children") or []:
        shown[c.get("kind") or ""] = shown.get(c.get("kind") or "", 0) + 1
    parts = []
    for k, total in sorted((n.get("kinds") or {}).items(), key=lambda kv: -kv[1]):
        left = total - shown.get(k, 0)
        if left > 0:
            parts.append(f"{left} more {_plural(left, k or 'thing').split(' ', 1)[1]}")
    return ", ".join(parts)


def tree_view(res: dict) -> Group:
    """The Tree tab: what sits under a thing, as a tree, children collapsed past the limit"""
    info = res.get("kind_info") or {}
    head = Text.assemble((res.get("label") or res["hierarchy"], f"bold {INK}"),
                         (f"  {' · '.join(res.get('relations') or [])}", DIM))
    if not res.get("roots"):
        return Group(head, Text("Nothing in this hierarchy yet: no relations of its types link two things.", style=DIM))

    def add(t: Tree, n: dict):
        lab = node_label(n, info)
        if n.get("seen"):
            lab.append("  ↻ also above: a second parent", style=WARN)
        elif n.get("children_total") and not n.get("children"):
            lab.append(f"  ▸ {n['children_total']} below", style=DIM)
        br = t.add(lab)
        for c in n.get("children") or []:
            add(br, c)
        if n.get("children") and n.get("more"):
            br.add(Text(f"… {_more(n)}", style=DIM))

    parts: list = [head]
    for r in res["roots"]:
        t = Tree(node_label(r, info), guide_style=DIM)
        for c in r.get("children") or []:
            add(t, c)
        if r.get("children") and r.get("more"):
            t.add(Text(f"… {_more(r)}", style=DIM))
        elif r.get("children_total") and not r.get("children"):
            t.label.append(f"  ▸ {r['children_total']} below", style=DIM)
        parts.append(t)
    return Group(*parts)


def breadcrumb(path: list[dict], info: dict | None = None) -> Text:
    out = Text()
    for i, n in enumerate(path):
        if i:
            out.append("  ›  ", style=DIM)
        last = i == len(path) - 1
        out.append(n.get("name") or n["id"], style=(f"bold {kind_color(n.get('kind') or '', info)}" if last else INK))
        if n.get("cycle"):
            out.append(" ↻", style=BAD)
    return out


def path_view(res: dict) -> Group:
    """`lattice path`: where a thing sits, from the top down"""
    info = res.get("kind_info") or {}
    head = Text.assemble((res.get("label") or res["hierarchy"], f"bold {INK}"), (f"  {' · '.join(res.get('relations') or [])}", DIM))
    parts: list = [head]
    paths = res.get("paths") or []
    if len(paths) > 1:
        parts.append(Text(f"{len(paths)} paths: something on the way has more than one parent.", style=WARN))
    for p in paths:
        parts += [Text(""), breadcrumb(p, info)]
        t = _table("level", "kind", "name", "id", "via")
        for i, n in enumerate(p):
            t.add_row(str(i), Text(n.get("kind") or "", style=kind_color(n.get("kind") or "", info)),
                      Text(("  " * i) + (n.get("name") or ""), style=INK), Text(n["id"], style=ACCENT), Text(n.get("via") or "", style=DIM))
        parts.append(t)
    if len(paths) == 1 and len(paths[0]) == 1:
        parts.append(Text("It has no parent here: it's at the top, or not in this hierarchy.", style=DIM))
    if res.get("cycle"):
        parts.append(Text("↻ the path comes back on itself: a cycle (see the issues, i on the Review tab).", style=BAD))
    return Group(*parts)


def by_thing(items: list[tuple[str, dict]]) -> list[tuple[str, str]]:
    """(thing, relation) pairs of one type and direction -> each thing once, with every period its relations give, or
    none when one of them has no dates (always). Two sources that say the same are two relations but one line in a view."""
    out: dict[str, list[str]] = {}
    for other, r in items:
        when = " to ".join(v for v in (r.get("valid_from"), r.get("valid_to")) if v)
        periods = out.setdefault(other, [])
        if when not in periods:
            periods.append(when)
    return [(other, "" if "" in periods else ", ".join(periods)) for other, periods in out.items()]


def neighbors_view(res: dict) -> Group:
    """the things around one, as a tree: grouped by relation and direction, then the next hop under each"""
    info = res.get("kind_info") or {}
    ents = {x["id"]: x for x in res["entities"]}
    depth = {x["id"]: x.get("depth", 0) for x in res["entities"]}
    by: dict[str, list] = {}
    for r in res.get("relations") or []:
        by.setdefault(r["from_entity"], []).append(("out", r, r["to_entity"]))
        if r["to_entity"] != r["from_entity"]:
            by.setdefault(r["to_entity"], []).append(("in", r, r["from_entity"]))
    root = ents.get(res["root"]) or {"id": res["root"]}
    t = Tree(node_label(root, info), guide_style=DIM)
    placed = {res["root"]}

    def grow(tree: Tree, eid: str):
        groups: dict = {}
        for d, r, other in by.get(eid, []):
            if depth.get(other, 0) != depth.get(eid, 0) + 1 or other in placed and other != eid:
                continue
            groups.setdefault((d, r["type"]), []).append((other, r))
        for (d, typ), rels in sorted(groups.items(), key=lambda kv: (kv[0][0] != "out", kv[0][1])):
            items = by_thing(rels)
            g = tree.add(Text.assemble(("→ " if d == "out" else "← ", ACCENT), (typ, f"bold {INK}"), (f"  {len(items)}", DIM)))
            for other, when in sorted(items, key=lambda x: (ents.get(x[0], {}).get("kind") or "", ents.get(x[0], {}).get("name") or "")):
                if other in placed:
                    continue
                placed.add(other)
                lab = node_label(ents.get(other) or {"id": other}, info)
                if when:
                    lab.append(f"  {when}", style=DIM)
                grow(g.add(lab), other)

    grow(t, res["root"])
    n = len(res["entities"]) - 1
    return Group(t, Text(f"{n} thing{'s' * (n != 1)} within {max(depth.values(), default=0)} hop"
                         f"{'s' * (max(depth.values(), default=0) != 1)}, {len(res.get('relations') or [])} relations.", style=DIM))


def _rel_arrow(frm: list, name: str, to: list, info=None) -> Text:
    out = Text()
    out.append(", ".join(frm) if frm else "any", style=INK if frm else DIM)
    out.append(f" ─{name}→ ", style=ACCENT)
    out.append(", ".join(to) if to else "any", style=INK if to else DIM)
    return out


def ontology_view(doc: dict, report: dict | None = None, ns: str = "") -> Group:
    """`lattice ontology show`: the ontology drawn as panels, with what the data uses next to each part"""
    rep = report or {}
    kinds, rels, idents = doc.get("kinds") or {}, doc.get("relations") or {}, doc.get("identifiers") or {}
    info = {k: v or {} for k, v in kinds.items()}
    head = Text.assemble((doc.get("label") or ns or "Ontology", f"bold {INK}"), (f"  {ns}" if ns and doc.get("label") else "", ACCENT),
                         ("   strict" if doc.get("strict") else "   not strict: undeclared kinds, types and schemes are accepted",
                          GOOD if doc.get("strict") else DIM))
    parts: list = [head]
    if doc.get("description"):
        parts.append(Text(doc["description"], style=DIM))
    used_k = rep.get("kinds") or {}
    t = _table("kind", "label", "entities", "description", title="Kinds")
    for k in list(kinds) + [k for k in used_k if k not in kinds]:
        v = kinds.get(k) or {}
        n = (used_k.get(k) or {}).get("entities", 0)
        ok = k in kinds or not k
        name = swatch(k, info) + Text(k or "(no kind)", style=INK if k in kinds else DIM if not k else BAD)
        t.add_row(name, v.get("label") or "", Text(str(n), style="" if n else DIM),
                  Text(v.get("description") or ("records that don't say what they are" if not k else "" if ok else "not declared"),
                       style=DIM if ok else BAD))
    parts += [Text(""), t]
    faces = doc.get("interfaces") or {}
    if faces:
        t = _table("interface", "signals", "verbs", "kinds that have it", title="Interfaces")
        for name, face in faces.items():
            by = []
            for k, v in kinds.items():
                has = (v or {}).get("implements") or {}
                if name in has:
                    where = ((has[name] if isinstance(has, dict) else None) or {}).get("where") or {}
                    by.append(k + (" whose " + " and ".join(f"{a} is {' or '.join(map(str, vs))}" for a, vs in where.items()) if where else ""))
            t.add_row(Text(name, style=f"bold {INK}"), ", ".join((face or {}).get("signals") or {}),
                      Text(", ".join((face or {}).get("verbs") or {}), style=ACCENT), Text("; ".join(by)) if by else Text("none", style=WARN))
        parts += [Text(""), t]
    used_r = rep.get("relations") or {}
    t = _table("relation", "connects", "relations", "notes", title="Relations")
    hier = {r for h in (doc.get("hierarchies") or {}).values() for r in ((h or {}).get("relations") or [(h or {}).get("relation")]) if r}
    for r in list(rels) + [r for r in used_r if r not in rels]:
        v = rels.get(r) or {}
        n = (used_r.get(r) or {}).get("relations", 0)
        notes = [x for x, on in (("dated", v.get("dated")), ("hierarchy", v.get("hierarchy") or r in hier)) if on]
        if r not in rels:
            notes = ["not declared"]
        t.add_row(Text(r, style=f"bold {ACCENT}" if r in rels else BAD), _rel_arrow(v.get("from") or [], r, v.get("to") or []),
                  Text(str(n), style="" if n else DIM), Text(", ".join(notes), style=BAD if r not in rels else DIM))
    parts += [Text(""), t]
    used_i = rep.get("identifiers") or {}
    t = _table("identifier", "match", "normalize", "rules", "records", title="Identifiers")
    for s in list(idents) + [s for s in used_i if s not in idents]:
        v = idents.get(s) or {}
        rules = [x for x, on in (("unique", v.get("unique")), ("across kinds", v.get("across_kinds")),
                                 (f"≥ {v.get('threshold')}", v.get("threshold"))) if on]
        norm = ", ".join(n if isinstance(n, str) else f"{n[0]!r}→{n[1]!r}" for n in v.get("normalize") or [])
        mode = v.get("match", "exact") if s in idents else "exact"
        t.add_row(Text(s, style=f"bold {INK}" if s in idents else BAD),
                  Text(mode, style={"exact": GOOD, "suggest": WARN, "similar": WARN, "lookup": DIM}.get(mode, "")),
                  Text(norm, style=DIM), ", ".join(rules) if s in idents else Text("not declared", style=BAD),
                  str((used_i.get(s) or {}).get("records", 0)))
    parts += [Text(""), t]
    hs = doc.get("hierarchies") or {}
    if hs or any((v or {}).get("hierarchy") for v in rels.values()):
        t = _table("hierarchy", "relations", "rules", title="Hierarchies")
        for name, h in hs.items():
            h = h or {}
            types = h.get("relations") or [h.get("relation")]
            rules = [] if h.get("single_parent", True) is False else ["one parent each"]
            if h.get("max_depth"):
                rules.append(f"at most {h['max_depth']} deep")
            for attr, values in (h.get("where") or {}).items():
                rules.append(f"only links whose {attr} is {', '.join(str(v) for v in values)}")
            for k, r in (h.get("kinds") or {}).items():
                r = r or {}
                rules.append(f"{k} {'needs a parent' if r.get('required') else 'goes'}"
                             + (f" under {', '.join(r['parents'])}" if r.get("parents") else ""))
            t.add_row(Text(name, style=f"bold {INK}"), Text(", ".join(x for x in types if x) + (" (down)" if h.get("direction") == "down" else ""),
                                                            style=ACCENT), "; ".join(rules))
        for r, v in rels.items():
            if (v or {}).get("hierarchy") and r not in hs:
                t.add_row(Text(r, style=f"bold {INK}"), Text(r, style=ACCENT), "one parent each")
        parts += [Text(""), t]
    fields, prio = doc.get("fields") or {}, doc.get("source_priority") or []
    if fields or prio:
        t = _table("field", "which source wins", title="Survivorship")
        if prio:
            t.add_row(Text("(every field)", style=DIM), " › ".join(prio))
        for f, v in fields.items():
            v = v or {}
            t.add_row(f, (" › ".join(v["priority"]) if v.get("priority") else Text("as above", style=DIM))
                      + ("" if v.get("conflicts") is not False else "   (differences aren't conflicts)"))
        parts += [Text(""), t]
    srcs = doc.get("sources") or {}
    if srcs:
        t = _table("source", "rules", title="Sources")
        for name, v in srcs.items():
            v = v or {}
            rules = (["identity only: links records, gives no values"] if v.get("identity_only") else []) + \
                [f"maps {f} ({len(m)} values)" for f, m in (v.get("values") or {}).items()]
            t.add_row(Text(name, style=f"bold {ACCENT}"), "; ".join(rules))
        parts += [Text(""), t]
    sc = doc.get("scoring") or {}
    if sc:
        parts += [Text(""), Text.assemble(("Scoring  ", f"bold {INK}"), (sc.get("model", "rules"), ACCENT),
                                          (f"   suggest above {sc.get('suggest_above', 0.05)}", DIM),
                                          (f"   join automatically at {sc['auto_join']}" if sc.get("auto_join") else "", WARN))]
    return Group(*parts)


def connections(doc: dict, report: dict | None = None) -> dict:
    """What connects to what: ``rows``, every kind with how many things there are of it; ``cols``, the kinds something points at;
    ``cells``, by the kinds at its two ends, each relation type with how many links join them and whether the ontology
    allows it, by the relation type's kinds and by which parents a hierarchy lets a kind have; and ``open``, the unused types that name no kinds at one end, which would otherwise be in no cell."""
    from .ontology import Ontology
    o, rep = Ontology(doc), report or {}

    def allowed(r: str, f: str, t: str) -> bool:
        if not o.relations:
            return True
        for h in o.hierarchies.values():
            child, parent = (f, t) if h["direction"] == "up" else (t, f)
            parents = (h["kinds"].get(child) or {}).get("parents")
            if r in h["relations"] and not h.get("where") and parents and parent not in parents:
                return False                      # an issue on the Review tab too
        return r in o.relations and o.allows(r, f, t)

    cells: dict[tuple[str, str], dict[str, tuple[int, bool]]] = {}
    for r, spec in o.relations.items():
        for f in spec.get("from") or []:
            for t in spec.get("to") or []:
                if allowed(r, f, t):
                    cells.setdefault((f, t), {})[r] = (0, True)
    for c in rep.get("links") or []:
        ends = (c["from_kind"], c["to_kind"])
        cells.setdefault(ends, {})[c["type"]] = (c["relations"], allowed(c["type"], *ends))
    used = rep.get("kinds") or {}
    kinds = list(dict.fromkeys([*o.kinds, *used, *(k for ends in cells for k in ends)]))
    return {"rows": [(k, (used.get(k) or {}).get("entities", 0)) for k in kinds],
            "cols": [k for k in kinds if any(t == k for _, t in cells)],
            "cells": {ends: [(r, n, ok) for r, (n, ok) in rels.items()] for ends, rels in cells.items()},
            "open": [r for r, spec in o.relations.items() if not (spec.get("from") and spec.get("to"))
                     and not (rep.get("relations") or {}).get(r)]}


def link_count(rtype: str, n: int, ok: bool) -> Text:
    """a relation type and how many links it has: amber when the ontology allows them and there are none, red when it doesn't"""
    return Text.assemble((rtype, (ACCENT if ok else BAD) if n else DIM), "  ", (f"{n:,}", INK if ok else BAD) if n else ("none", WARN))


def connections_words(con: dict) -> Text:
    """what the colors say, for those there are"""
    rels = [x for cell in con["cells"].values() for x in cell]
    out = Text(style=DIM)
    if any(not n for _, n, _ in rels):
        out.append("An amber none: the ontology allows it, but nothing is linked that way. ")
    if any(not ok for _, _, ok in rels):
        out.append("Red: linked that way, but the ontology doesn't allow it. ", style=BAD)
    if con["open"]:
        out.append(f"Not used, and open to any kind at one end or both: {', '.join(con['open'])}.")
    if not rels and not con["open"]:
        out.append("No relations here, and the ontology declares none.")
    return out


def connections_list(con: dict, info: dict) -> Group:
    """what connects to what, for a phone: each kind, and below it what it points at"""
    parts: list = []
    for k, n in con["rows"]:
        to = [(t, x) for t in con["cols"] for x in con["cells"].get((k, t), [])]
        if to:
            parts += [Text.assemble(swatch(k, info), (k or "(no kind)", f"bold {INK}"), (f"  {n:,}", DIM)),
                      *(Text.assemble("  ", link_count(*x), (" → ", DIM), swatch(t, info), t or "(no kind)") for t, x in to), Text("")]
    return Group(*parts)


def schema_tree(doc: dict, report: dict | None = None, ns: str = "") -> Group:
    """`lattice ontology graph`: how kinds connect, as trees. Each hierarchy's kinds top down, then each kind with
    the relations leaving it and the kinds they reach, with counts from the data. Use the ontology doesn't allow is
    marked in red."""
    from .ontology import Ontology
    o = Ontology(doc)
    rep = report or {}
    info = {k: v for k, v in o.kinds.items()}
    links = rep.get("links") or []
    counts = {k: (v or {}).get("entities", 0) for k, v in (rep.get("kinds") or {}).items()}

    def kind_text(k: str, n: int | None = None) -> Text:
        out = swatch(k, info) + Text(k or "(no kind)", style=f"bold {INK}" if k in o.kinds or not o.kinds else BAD)
        if n is None:
            n = counts.get(k)
        if n:
            out.append(f"  {n}", style=DIM)
        return out

    parts: list = [Text.assemble(("Schema", f"bold {INK}"), (f"  {ns}" if ns else "", ACCENT))]
    # hierarchies: kinds under the kinds they may sit under (the rules, then what the data does)
    for name, h in o.hierarchies.items():
        under: dict[str, set] = {}
        for k, r in h["kinds"].items():
            for p in r["parents"]:
                under.setdefault(p, set()).add(k)
        for c in links:
            if c["type"] in h["relations"]:
                child, parent = (c["from_kind"], c["to_kind"]) if h["direction"] == "up" else (c["to_kind"], c["from_kind"])
                under.setdefault(parent, set()).add(child)
        if not under:
            continue
        kids = {k for v in under.values() for k in v}
        tops = sorted(k for k in under if k not in kids) or sorted(under)[:1]
        t = Tree(Text.assemble(("Hierarchy ", DIM), (h["label"], f"bold {INK}"), (f"  {' · '.join(h['relations'])}", ACCENT)),
                 guide_style=DIM)

        def down(node, k, path):
            for c in sorted(under.get(k, ())):
                rule = h["kinds"].get(c) or {}
                bad = rule.get("parents") and k not in rule["parents"]
                lab = kind_text(c)
                if rule.get("required"):
                    lab.append("  needs a parent", style=DIM)
                if bad:
                    lab.append(f"  not allowed under {k}", style=BAD)
                if c in path:
                    node.add(lab + Text("  ↻ (nests in itself)", style=DIM))
                    continue
                down(node.add(lab), c, path | {c})
        for top in tops:
            down(t.add(kind_text(top)), top, {top})
        parts += [Text(""), t]
    # every kind: what leaves it, and what arrives
    out_by: dict[str, list] = {}
    in_by: dict[str, list] = {}
    for c in links:
        out_by.setdefault(c["from_kind"], []).append(c)
        in_by.setdefault(c["to_kind"], []).append(c)
    declared = {k: (v.get("from") or [], v.get("to") or []) for k, v in o.relations.items()}
    t = Tree(Text("Kinds and how they connect", style=f"bold {INK}"), guide_style=DIM)
    every = list(o.kinds) + sorted({k for k in list(out_by) + list(in_by) if k not in o.kinds})
    for k in every:
        node = t.add(kind_text(k))
        seen_types = set()
        for c in sorted(out_by.get(k, []), key=lambda c: (c["type"], c["to_kind"])):
            seen_types.add(c["type"])
            ok = o.allows(c["type"], c["from_kind"], c["to_kind"]) and (c["type"] in o.relations or not o.strict)
            lab = Text.assemble((f"─{c['type']}→ ", ACCENT if ok else BAD), kind_text(c["to_kind"], 0), (f"  {c['relations']}", DIM))
            if not ok:
                lab.append("  the ontology doesn't allow this", style=BAD)
            node.add(lab)
        for r, (frm, to) in declared.items():         # declared, not used yet
            if r not in seen_types and k in frm:
                node.add(Text.assemble((f"─{r}→ ", DIM), (", ".join(to) or "any", DIM), ("  none yet", DIM)))
        ins = sorted(in_by.get(k, []), key=lambda c: (c["type"], c["from_kind"]))
        if ins:
            node.add(Text.assemble(("← ", DIM), *[x for i, c in enumerate(ins) for x in
                                                  (((", ", DIM),) if i else ()) + ((f"{c['from_kind'] or '(no kind)'} {c['type']}", DIM),)]))
    parts += [Text(""), t]
    return Group(*parts)


def hierarchies_view(hs: list[dict]) -> Group:
    if not hs:
        return Group(Text("No hierarchies. Declare one in the ontology (hierarchies:, or hierarchy: true on a relation type) "
                          "to check its rules and browse it in the Tree tab.", style=DIM))
    t = _table("hierarchy", "relations", "things", "tops", "depth", "problems", title="Hierarchies")
    for h in hs:
        probs = Text(str(h["problems"]), style=BAD if h["problems"] else GOOD)
        if h["by_rule"]:
            probs.append("  " + ", ".join(f"{n} {RULE_WORDS.get(r, r)}" for r, n in h["by_rule"].items()), style=DIM)
        t.add_row(Text(h["name"], style=f"bold {INK}"), Text(", ".join(h["relations"]), style=ACCENT), str(h["nodes"]),
                  str(h["roots"]), str(h["depth"]), probs)
    return Group(t, Text("The Review tab's issues (i) list each one's problems; the Tree tab browses it.", style=DIM))


RULE_WORDS = {"parents": "with two parents", "parent_kind": "under the wrong kind", "orphan": "with no parent",
              "cycle": "in a cycle", "depth": "too deep"}


def hierarchy_check_view(c: dict) -> Group:
    s = c["stats"]
    head = Text.assemble((c.get("label") or c["hierarchy"], f"bold {INK}"),
                         (f"   {s['nodes']} things, {s['roots']} at the top, {s['depth']} levels deep", DIM))
    if not c["total"]:
        return Group(head, Text("Every rule holds.", style=GOOD))
    t = _table("problem", "thing", "kind", "detail")
    for p in c["problems"]:
        t.add_row(Text(RULE_WORDS.get(p["rule"], p["rule"]), style=WARN), Text.assemble((p.get("name") or "", INK), "\n", (p["entity"], ACCENT)),
                  Text(p.get("kind") or "", style=DIM), p.get("detail") or "")
    more = c["total"] - len(c["problems"])
    return Group(head, t, Text((f"… {more} more. " if more else "") + "Fix them in the source that sent the relation; "
                               "the next sync clears them.", style=DIM))


BAND_STYLE = {"high": GOOD, "medium": WARN, "low": BAD}


def facet_line(name: str, counts: dict, chosen=None, width: int = 6) -> Text:
    out = Text(f"{name:<11}", style=DIM)
    for i, (k, n) in enumerate(list(counts.items())[:width]):
        if i:
            out.append("  ·  ", style=DIM)
        style = BAND_STYLE.get(k, INK) if name == "band" else INK
        out.append(str(k) if k != "" else "(no kind)", style=f"bold {style}" + (" underline" if chosen == k else ""))
        out.append(f" {n}", style=DIM)
    if len(counts) > width:
        out.append(f"  ·  {len(counts) - width} more", style=DIM)
    return out


def queue_view(q: dict, filters: dict | None = None) -> Group:
    """The review queue: the open suggestions as a work list, with how the queue splits"""
    filters = {k: v for k, v in (filters or {}).items() if v not in (None, "", False)}
    head = Text.assemble(("Review queue", f"bold {INK}"), (f"   {q['open']} open", ACCENT))
    if filters:
        head.append("   " + " ".join(f"{k}={v}" for k, v in filters.items()), style=DIM)
        head.append(f"   {q['total']} match", style=INK)
    head.append(f"   by {q.get('sort', 'score')}", style=DIM)
    parts: list = [head]
    if not q["open"]:
        return Group(head, Text("Nothing waiting: every suggestion is settled.", style=DIM))
    f = q.get("facets") or {}
    parts += [facet_line(d, f.get(d) or {}, filters.get(d)) for d in ("band", "kind", "identifier", "source") if f.get(d)]
    items = q.get("items") or []
    if items:
        t = _table("#", "score", "one side", "the other", "evidence", "open")
        start = q.get("offset", 0)
        for i, s in enumerate(items, start + 1):
            ev = "; ".join(f"{r['identifier']} " + ("equal" if r.get("match") == "same" else f"{round((r.get('ratio') or 0) * 100)}% alike")
                           for r in s.get("reasons") or [])
            side = (lambda p: Text.assemble((s.get(f"{p}_name") or s[p], INK), "\n", (s.get(f"{p}_kind") or "—", DIM),
                                            ("  " + s[p], DIM)))
            t.add_row(Text(str(i), style=DIM), Text(f"{s['score']:.2f}", style=f"bold {BAND_STYLE.get(s.get('band'), INK)}"),
                      side("a"), side("b"), Text(ev, style=DIM), Text(_ago(s.get("since")) if s.get("since") else "", style=DIM))
        parts += [Text(""), t]
        shown = f"{start + 1}–{start + len(items)} of {q['total']}"
        parts.append(Text(f"{shown}. Work them in the console's Review tab.", style=DIM))
    else:
        parts.append(Text("No open suggestion matches.", style=DIM))
    return Group(*parts)


def queue_change_line(c: dict) -> Text:
    out = Text()
    when = time.strftime("%H:%M", time.localtime(float(c["at"]))) if c.get("at") else ""
    out.append(f"{c['seq']:>5}  {when:<6} ", style=DIM)
    out.append(f"{c['change']:<6}", style=GOOD if c["change"] == "open" else ACCENT)
    out.append(f" {c.get('score') or 0:.2f}", style=BAND_STYLE.get(c.get("band") or "", DIM))
    out.append(f"  {_fit(c.get('a_name') or c['a'], 24)} ", style=INK)
    out.append("~ ", style=DIM)
    out.append(f"{_fit(c.get('b_name') or c['b'], 24)}", style=INK)
    if c.get("kind"):
        out.append(f"  {c['kind']}", style=DIM)
    if c["change"] == "close":
        out.append(f"  {c.get('reason', '').replace('_', ' ')}", style=INK)
        cause = cause_text(c.get("cause"))
        if cause:
            out.append(f" ← {cause}", style=DIM)
    return out
