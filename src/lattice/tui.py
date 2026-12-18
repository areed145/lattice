"""``lattice tui``: a full-screen, keyboard-driven terminal UI on a running Lattice, built on Textual.

Four screens, one key each:

  1 Queue      the review queue, filtered and sorted; s same, d different, k skip, u undo, with both sides
               side by side below the list
  2 Tree       a hierarchy, opened a level at a time; the selected thing and where it sits on the right
  3 Neighbors  the things around one entity, grouped by relation, opened a hop at a time
  4 Ontology   the ontology drawn, and the schema as trees

g goes to any reference (an id, source:key or scheme=value), n shows the selected thing's neighbors, / filters
the queue, o changes its order, r reloads, ? lists every key, q quits.

Everything goes through :class:`lattice.client.Lattice`, like the rest of the CLI, and draws with the same Rich
views (lattice.console), so the TUI and the commands always agree. Lattice's calls run in worker threads, so the
screen never waits on a resolve.
"""
from __future__ import annotations

import getpass

from rich.console import Group
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import DataTable, Footer, Header, Input, Static, TabbedContent, TabPane, Tree

from . import console as C

SORTS = ["score", "uncertain", "impact", "oldest"]
FILTER_KEYS = {"kind": "kind", "source": "source", "identifier": "identifier", "id": "identifier", "band": "band",
               "match": "match", "min": "min_score", "max": "max_score", "sort": "sort"}
HELP = """\
[b]Anywhere[/]
  1 2 3 4     queue, tree, neighbors, ontology
  g           go to a thing: an id, source:key or scheme=value
  n           the neighbors of the selected thing
  r           reload
  ?           this list
  q           quit

[b]Queue[/]
  ↑ ↓         move through the open pairs (both sides show below)
  s           same thing: join them
  d           different: keep them apart for good
  k           skip this pair for now
  u           undo your last answer
  /           filter: kind=tag source=ner band=high id=description min=0.8 sort=impact
  o           change the order: score, uncertain, impact, oldest

[b]Tree[/]
  → or enter  open a level;  ←  close it
  h           the next hierarchy

[b]Neighbors[/]
  → or enter  open the next hop;  enter on a thing shows it
"""


def parse_filter(text: str) -> dict:
    """'kind=tag band=high min=0.8' -> queue arguments; a bare word is a kind"""
    out: dict = {}
    for tok in text.split():
        k, eq, v = tok.partition("=")
        if not eq:
            k, v = "kind", tok
        key = FILTER_KEYS.get(k.lower())
        if not key:
            raise ValueError(f"{k}: one of {', '.join(sorted(FILTER_KEYS))}")
        if key in ("min_score", "max_score"):
            v = float(v)
        out[key] = v
    return out


class GoTo(ModalScreen[str]):
    """ask for a reference"""
    BINDINGS = [Binding("escape", "dismiss('')", "cancel")]

    def compose(self) -> ComposeResult:
        yield Input(placeholder="an entity id, source:key, or scheme=value", id="goto")

    @on(Input.Submitted)
    def done(self, ev: Input.Submitted) -> None:
        self.dismiss(ev.value.strip())


class FilterBox(ModalScreen[str]):
    BINDINGS = [Binding("escape", "dismiss(None)", "cancel")]

    def __init__(self, current: str):
        super().__init__()
        self.current = current

    def compose(self) -> ComposeResult:
        yield Input(value=self.current, placeholder="kind=tag source=ner band=high id=description min=0.8 sort=impact",
                    id="filter")

    @on(Input.Submitted)
    def done(self, ev: Input.Submitted) -> None:
        self.dismiss(ev.value.strip())


class Help(ModalScreen[None]):
    BINDINGS = [Binding("escape,question_mark,q", "dismiss", "close")]

    def compose(self) -> ComposeResult:
        yield VerticalScroll(Static(HELP, id="help"))


class QueueTable(DataTable):
    BINDINGS = [
        Binding("s", "app.answer('same')", "same"),
        Binding("d", "app.answer('different')", "different"),
        Binding("k", "app.skip", "skip"),
        Binding("u", "app.undo", "undo"),
        Binding("slash", "app.filter", "filter"),
        Binding("o", "app.order", "order"),
    ]


class OpenTree(Tree):
    """a tree that opens with → and closes (or steps out) with ←"""
    BINDINGS = [Binding("right", "open", "open", show=False), Binding("left", "close", "close", show=False)]

    def action_open(self) -> None:
        node = self.cursor_node
        if node is not None and node.allow_expand and not node.is_expanded:
            node.expand()
        elif node is not None and node.children:
            self.move_cursor(node.children[0])

    def action_close(self) -> None:
        node = self.cursor_node
        if node is None:
            return
        if node.is_expanded and node.children:
            node.collapse()
        elif node.parent is not None and not node.parent.is_root:
            self.move_cursor(node.parent)


class HierTree(OpenTree):
    BINDINGS = [Binding("h", "app.next_hierarchy", "hierarchy")]


class LatticeTUI(App):
    TITLE = "Lattice"
    CSS = """
    Screen { background: #111217; }
    TabbedContent { height: 1fr; }
    #qhead { height: auto; padding: 0 1; }
    #queue { height: 1fr; }
    #pair { height: 1fr; border-top: solid #4f74f0; }
    #tree, #nbrs { width: 45%; border-right: solid #4f74f0; }
    .side { width: 1fr; padding: 0 1; }
    #status { height: 1; padding: 0 1; color: #9ca3af; }
    GoTo, FilterBox { align: center middle; }
    GoTo Input, FilterBox Input { width: 80; }
    Help { align: center middle; }
    Help VerticalScroll { width: 70; height: 80%; border: solid #4f74f0; background: #181b1f; padding: 1 2; }
    """
    BINDINGS = [
        Binding("1", "tab('queue')", "queue"), Binding("2", "tab('tree')", "tree"),
        Binding("3", "tab('neighbors')", "neighbors"), Binding("4", "tab('ontology')", "ontology"),
        Binding("g", "goto", "go to"), Binding("n", "neighbors", "neighbors", show=False),
        Binding("r", "reload", "reload"), Binding("question_mark", "help", "keys"), Binding("q", "quit", "quit"),
    ]

    def __init__(self, lt, by: str = ""):
        super().__init__()
        self.lt = lt
        self.by = by or _user()
        self.filters: dict = {}
        self.sort = "score"
        self.items: list[dict] = []
        self.skipped: set = set()
        self.undo_stack: list[dict] = []
        self.hiers: list[dict] = []
        self.hier: str | None = None
        self.selected: str | None = None          # the entity the tree or neighbors last showed
        self.focus_id: str | None = None          # the neighbors screen's root

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(initial="queue-tab"):
            with TabPane("Queue", id="queue-tab"):
                yield Static(id="qhead")
                yield QueueTable(id="queue", cursor_type="row", zebra_stripes=True)
                yield VerticalScroll(Static(id="pairview"), id="pair")
            with TabPane("Tree", id="tree-tab"):
                with Horizontal():
                    yield HierTree("hierarchy", id="tree")
                    yield VerticalScroll(Static(id="treeside"), classes="side")
            with TabPane("Neighbors", id="neighbors-tab"):
                with Horizontal():
                    yield OpenTree("neighbors", id="nbrs")
                    yield VerticalScroll(Static(id="nbrside"), classes="side")
            with TabPane("Ontology", id="ontology-tab"):
                yield VerticalScroll(Static(id="onto"))
        yield Static(id="status")
        yield Footer()

    def on_mount(self) -> None:
        self.sub_title = self.lt.ns
        t = self.query_one("#queue", DataTable)
        t.add_columns("#", "score", "one side", "kind", "the other", "kind ", "evidence")
        self.query_one("#tree", Tree).show_root = False
        self.query_one("#nbrs", Tree).show_root = False
        self.load_queue()
        self.load_hierarchies()
        self.load_ontology()
        t.focus()

    def say(self, msg: str, style: str = "") -> None:
        self.query_one("#status", Static).update(Text(msg, style=style or C.DIM))

    def action_tab(self, name: str) -> None:
        self.query_one(TabbedContent).active = f"{name}-tab"
        target = {"queue": "#queue", "tree": "#tree", "neighbors": "#nbrs"}.get(name)
        if target:
            self.query_one(target).focus()

    def action_help(self) -> None:
        self.push_screen(Help())

    def action_reload(self) -> None:
        self.load_queue()
        self.load_hierarchies()
        self.load_ontology()
        if self.focus_id:
            self.load_neighbors(self.focus_id)

    # ------------------------------------------------------------------ the queue
    @work(thread=True, exclusive=True, group="queue")
    def load_queue(self, keep: int | None = None) -> None:
        try:
            q = self.lt.queue(**self.filters, sort=self.sort, limit=500 + len(self.skipped))
        except Exception as e:  # shown, not raised: the screen stays up
            self.call_from_thread(self.say, f"queue: {e}", C.BAD)
            return
        self.call_from_thread(self._show_queue, q, keep)

    def _show_queue(self, q: dict, keep: int | None) -> None:
        self.items = [s for s in q["items"] if s["key"] not in self.skipped]
        head = [Text.assemble(("Review queue", f"bold {C.INK}"), (f"   {q['open']} open", C.ACCENT),
                              (f"   {q['total']} match" if self.filters else "", C.INK),
                              ("   " + " ".join(f"{k}={v}" for k, v in self.filters.items()) if self.filters else "", C.DIM),
                              (f"   by {self.sort}", C.DIM), (f"   {len(self.skipped)} skipped" if self.skipped else "", C.DIM))]
        f = q.get("facets") or {}
        head += [C.facet_line(d, f.get(d) or {}, self.filters.get(d)) for d in ("band", "kind", "source") if f.get(d)]
        self.query_one("#qhead", Static).update(Group(*head))
        t = self.query_one("#queue", DataTable)
        t.clear()
        for i, s in enumerate(self.items, 1):
            ev = "; ".join(f"{r['identifier']} " + ("equal" if r.get("match") == "same" else f"{round((r.get('ratio') or 0) * 100)}%")
                           for r in s.get("reasons") or [])
            t.add_row(Text(str(i), style=C.DIM), Text(f"{s['score']:.2f}", style=f"bold {C.BAND_STYLE.get(s['band'], C.INK)}"),
                      Text(C._fit(s.get("a_name") or s["a"], 30), style=C.INK), Text(s.get("a_kind") or "—", style=C.DIM),
                      Text(C._fit(s.get("b_name") or s["b"], 30), style=C.INK), Text(s.get("b_kind") or "—", style=C.DIM),
                      Text(C._fit(ev, 40), style=C.DIM), key=s["key"])
        if not self.items:
            self.query_one("#pairview", Static).update(Text("Nothing waiting here. " + (
                "Clear the filter with / and an empty line." if self.filters else "Every suggestion is settled."), style=C.DIM))
            return
        row = min(keep or 0, len(self.items) - 1)
        t.move_cursor(row=row)
        self.show_pair(self.items[row])

    @on(DataTable.RowHighlighted, "#queue")
    def _highlight(self, ev: DataTable.RowHighlighted) -> None:
        if 0 <= ev.cursor_row < len(self.items):
            self.show_pair(self.items[ev.cursor_row])

    @work(thread=True, exclusive=True, group="pair")
    def show_pair(self, s: dict) -> None:
        try:
            a, b = self.lt.entity(s["a"]), self.lt.entity(s["b"])
        except Exception as e:  # the pair moved under us: a reload will catch up
            self.call_from_thread(self.say, f"{e}", C.WARN)
            return
        pos = f"{self.items.index(s) + 1 if s in self.items else '?'} of {len(self.items)}"
        self.call_from_thread(self.query_one("#pairview", Static).update, C.pair_view(s, a, b, pos))
        self.selected = s["a"]

    def _current(self) -> tuple[int, dict | None]:
        t = self.query_one("#queue", DataTable)
        i = t.cursor_row
        return i, (self.items[i] if 0 <= i < len(self.items) else None)

    def action_answer(self, what: str) -> None:
        i, s = self._current()
        if s:
            self.decide(s, what == "same", i)

    @work(thread=True, group="decide")
    def decide(self, s: dict, same: bool, row: int) -> None:
        self.call_from_thread(self.say, f"{'joining' if same else 'keeping apart'} {s.get('a_name')} and {s.get('b_name')}…")
        try:
            res = self.lt.decide(s["a"], s["b"], same=same, by=self.by, why="lattice tui")
        except Exception as e:
            self.call_from_thread(self.say, f"not recorded: {e}", C.BAD)
            return
        self.undo_stack.append({"decision": res["id"], "pair": s})
        word = f"joined, now {res.get('entity')}" if same else "kept apart"
        self.call_from_thread(self.say, f"decision {res['id']}: {s.get('a_name')} and {s.get('b_name')} {word}. u undoes it.",
                              C.GOOD if same else C.ACCENT)
        self.call_from_thread(self.load_queue, row)

    def action_skip(self) -> None:
        i, s = self._current()
        if s:
            self.skipped.add(s["key"])
            self.say(f"skipped {s.get('a_name')} and {s.get('b_name')} for this session")
            self.load_queue(i)

    @work(thread=True, group="decide")
    def action_undo(self) -> None:
        if not self.undo_stack:
            self.call_from_thread(self.say, "nothing to undo in this session", C.WARN)
            return
        last = self.undo_stack.pop()
        try:
            self.lt.undecide(last["decision"])
        except Exception as e:
            self.call_from_thread(self.say, f"couldn't undo decision {last['decision']}: {e}", C.BAD)
            return
        self.call_from_thread(self.say, f"undid decision {last['decision']}")
        self.call_from_thread(self.load_queue, 0)

    def action_filter(self) -> None:
        now = " ".join(f"{k}={v}" for k, v in self.filters.items())

        def done(text: str | None) -> None:
            if text is None:
                return
            try:
                f = parse_filter(text)
            except ValueError as e:
                self.say(str(e), C.BAD)
                return
            self.sort = f.pop("sort", self.sort)
            if self.sort not in SORTS:
                self.say(f"sort: one of {', '.join(SORTS)}", C.BAD)
                self.sort = "score"
            self.filters = f
            self.load_queue(0)
        self.push_screen(FilterBox(now), done)

    def action_order(self) -> None:
        self.sort = SORTS[(SORTS.index(self.sort) + 1) % len(SORTS)]
        self.say(f"order: {self.sort}")
        self.load_queue(0)

    # ------------------------------------------------------------------ the tree
    @work(thread=True, exclusive=True, group="tree")
    def load_hierarchies(self) -> None:
        try:
            self.hiers = self.lt.hierarchies()
        except Exception as e:
            self.call_from_thread(self.say, f"hierarchies: {e}", C.BAD)
            return
        if self.hiers and self.hier not in {h["name"] for h in self.hiers}:
            self.hier = self.hiers[0]["name"]
        self.call_from_thread(self._tree_roots)

    def _tree_roots(self) -> None:
        tree = self.query_one("#tree", Tree)
        tree.clear()
        side = self.query_one("#treeside", Static)
        if not self.hiers:
            side.update(Text("No hierarchies: declare one in the ontology (hierarchies:, or hierarchy: true on a relation "
                             "type) to browse it here.", style=C.DIM))
            return
        h = next(x for x in self.hiers if x["name"] == self.hier)
        tree.root.set_label(h["label"])
        side.update(Group(C.hierarchies_view(self.hiers), Text(""),
                          Text("h for the next hierarchy; → opens a level.", style=C.DIM)))
        self.fill(tree.root, None)

    def action_next_hierarchy(self) -> None:
        if self.hiers:
            names = [h["name"] for h in self.hiers]
            self.hier = names[(names.index(self.hier) + 1) % len(names)]
            self._tree_roots()

    @work(thread=True, group="tree-fill")
    def fill(self, node, eid: str | None) -> None:
        try:
            res = self.lt.tree(eid, hierarchy=self.hier, depth=1, limit=500)
        except Exception as e:
            self.call_from_thread(self.say, f"tree: {e}", C.BAD)
            return
        kids = res["roots"] if eid is None else (res["roots"][0].get("children") or [])
        more = 0 if eid is None else res["roots"][0].get("more", 0)
        self.call_from_thread(self._add_kids, node, kids, more, res.get("kind_info") or {})

    def _add_kids(self, node, kids: list, more: int, info: dict) -> None:
        node.remove_children()
        for k in kids:
            lab = C.node_label(k, info, show_id=False)
            if k.get("children_total"):
                lab.append(f"  {k['children_total']}", style=C.DIM)
            node.add(lab, data={"id": k["id"], "loaded": False}, allow_expand=bool(k.get("children_total")))
        if more:
            node.add_leaf(Text(f"… {more} more", style=C.DIM))
        node.data = {**(node.data or {}), "loaded": True}
        if node.is_root and node.children:
            self.query_one("#tree", Tree).move_cursor(node.children[0])

    @on(Tree.NodeExpanded, "#tree")
    def _tree_open(self, ev: Tree.NodeExpanded) -> None:
        d = ev.node.data or {}
        if d.get("id") and not d.get("loaded"):
            ev.node.add_leaf(Text("…", style=C.DIM))
            self.fill(ev.node, d["id"])

    @on(Tree.NodeHighlighted, "#tree")
    def _tree_pick(self, ev: Tree.NodeHighlighted) -> None:
        d = ev.node.data or {}
        if d.get("id"):
            self.selected = d["id"]
            self.show_entity(d["id"], "#treeside")

    @work(thread=True, exclusive=True, group="side")
    def show_entity(self, eid: str, where: str) -> None:
        try:
            e = self.lt.entity(eid)
            paths = []
            for h in self.hiers:
                p = self.lt.path(eid, hierarchy=h["name"])
                if any(len(x) > 1 for x in p["paths"]):
                    paths.append((h["label"], p))
        except Exception as ex:
            self.call_from_thread(self.say, f"{ex}", C.WARN)
            return
        parts = []
        for label, p in paths:
            for x in p["paths"]:
                parts.append(Text.assemble((f"{label}  ", C.DIM), C.breadcrumb(x, p.get("kind_info"))))
        if parts:
            parts.append(Text(""))
        self.call_from_thread(self.query_one(where, Static).update, Group(*parts, C.entity_view(e)))

    # ------------------------------------------------------------------ neighbors
    def action_neighbors(self) -> None:
        if self.selected:
            self.load_neighbors(self.selected)
            self.action_tab("neighbors")

    def action_goto(self) -> None:
        def done(ref: str) -> None:
            if ref:
                self.find(ref)
        self.push_screen(GoTo(), done)

    @work(thread=True, group="find")
    def find(self, ref: str) -> None:
        try:
            hits = self.lt.lookup_all(ref) if not ref.startswith("lt-") else [self.lt.entity(ref)["id"]]
        except Exception as e:
            self.call_from_thread(self.say, f"{ref}: {e}", C.BAD)
            return
        if len(hits) != 1:
            self.call_from_thread(self.say, f"{ref} names {'no entity' if not hits else f'{len(hits)} entities'}", C.WARN)
            return
        self.selected = hits[0]
        self.call_from_thread(self.load_neighbors, hits[0])
        self.call_from_thread(self.action_tab, "neighbors")

    @work(thread=True, exclusive=True, group="nbrs")
    def load_neighbors(self, eid: str) -> None:
        try:
            res = self.lt.neighbors(eid, depth=1)
        except Exception as e:
            self.call_from_thread(self.say, f"neighbors: {e}", C.BAD)
            return
        self.focus_id = res["root"]
        self.call_from_thread(self._nbrs_root, res)
        self.show_entity(res["root"], "#nbrside")

    def _nbrs_root(self, res: dict) -> None:
        tree = self.query_one("#nbrs", Tree)
        tree.clear()
        info = res.get("kind_info") or {}
        root = next((x for x in res["entities"] if x["id"] == res["root"]), {"id": res["root"]})
        top = tree.root.add(C.node_label(root, info, show_id=False), data={"id": root["id"], "loaded": True}, expand=True)
        self._add_hops(top, res, root["id"], set())
        tree.move_cursor(top)

    def _add_hops(self, node, res: dict, eid: str, skip: set) -> None:
        info = res.get("kind_info") or {}
        ents = {x["id"]: x for x in res["entities"]}
        groups: dict = {}
        for r in res.get("relations") or []:
            if r["from_entity"] == eid and r["to_entity"] not in skip:
                groups.setdefault(("out", r["type"]), []).append((r["to_entity"], r))
            elif r["to_entity"] == eid and r["from_entity"] not in skip:
                groups.setdefault(("in", r["type"]), []).append((r["from_entity"], r))
        for (d, typ), items in sorted(groups.items(), key=lambda kv: (kv[0][0] != "out", kv[0][1])):
            g = node.add(Text.assemble(("→ " if d == "out" else "← ", C.ACCENT), (typ, f"bold {C.RAMP[2]}"), (f"  {len(items)}", C.DIM)),
                         expand=len(groups) <= 6)
            for other, r in sorted(items, key=lambda x: ((ents.get(x[0]) or {}).get("kind") or "", (ents.get(x[0]) or {}).get("name") or "")):
                lab = C.node_label(ents.get(other) or {"id": other}, info, show_id=False)
                when = " to ".join(v for v in (r.get("valid_from"), r.get("valid_to")) if v)
                if when:
                    lab.append(f"  {when}", style=C.DIM)
                g.add(lab, data={"id": other, "loaded": False, "from": eid})

    @on(Tree.NodeExpanded, "#nbrs")
    def _nbr_open(self, ev: Tree.NodeExpanded) -> None:
        d = ev.node.data or {}
        if d.get("id") and not d.get("loaded"):
            d["loaded"] = True
            self.hop(ev.node, d["id"], d.get("from"))

    @work(thread=True, group="hop")
    def hop(self, node, eid: str, came_from: str | None) -> None:
        try:
            res = self.lt.neighbors(eid, depth=1)
        except Exception as e:
            self.call_from_thread(self.say, f"neighbors: {e}", C.BAD)
            return
        self.call_from_thread(self._add_hops, node, res, eid, {came_from} if came_from else set())

    @on(Tree.NodeHighlighted, "#nbrs")
    def _nbr_pick(self, ev: Tree.NodeHighlighted) -> None:
        d = ev.node.data or {}
        if d.get("id"):
            self.selected = d["id"]
            self.show_entity(d["id"], "#nbrside")

    # ------------------------------------------------------------------ the ontology
    @work(thread=True, exclusive=True, group="onto")
    def load_ontology(self) -> None:
        try:
            rep = self.lt.ontology_report()
        except Exception as e:
            self.call_from_thread(self.say, f"ontology: {e}", C.BAD)
            return
        view = Group(C.ontology_view(rep["ontology"], rep, self.lt.ns), Text(""), C.schema_tree(rep["ontology"], rep, self.lt.ns))
        self.call_from_thread(self.query_one("#onto", Static).update, view)


def _user() -> str:
    try:
        return getpass.getuser()
    except Exception:  # no user name in this environment
        return "tui"


def run(lt, a) -> int:
    lt.info()                                   # fail here, with the CLI's message, if Lattice isn't there
    LatticeTUI(lt, by=getattr(a, "by", None) or "").run()
    return 0
