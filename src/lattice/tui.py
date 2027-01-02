"""The keyboard console: Lattice's interactive interface, opened by ``lattice`` with no command.

(The other way to run Lattice is headless, ``lattice serve``: see :mod:`lattice.app`. Pipelines and cron jobs use
the few scripting commands in :mod:`lattice.cli`.)

It opens on a splash of the ``lattice`` banner (any key skips it), then six tabs:

* **Home**: what needs a look, the service and each namespace at a glance (entities, records, suggestions, issues), its
  sources and when each last synced, and the latest events.
* **Things**: search by name, kind or source (``/``); the highlighted thing is shown below. ``c`` lists joined
  things whose sources disagree, ``x`` splits a record off, and ``j`` / ``a`` join it with, or keep it apart from, any
  other thing. ``e`` opens a thing's own screen, to change its values and relations or retire it (:mod:`lattice.tui_edit`);
  ``space`` marks things, so that ``e`` changes them all; ``+`` adds one and ``w`` lists the retired.
* **Tree**: a hierarchy, opened a level at a time; the selected thing and where it sits on the right. ``h`` the
  next hierarchy, ``v`` draws it as a map: what the selected thing is under and what is under it.
* **Review**: the suggestions to answer, filtered and sorted; the highlighted pair's two sides are shown below. ``s``
  same thing, ``d`` different, ``k`` skip, ``u`` undo, ``/`` filter, ``o`` change the order. ``i`` shows the issues
  instead: refused joins, relations that point at nothing, and each hierarchy's broken rules.
* **Ontology**: the ontology drawn, the schema as trees, and the probabilistic model's weights.
* **History**: every decision and every edit by hand, newest first (``z`` takes the highlighted one back, after a confirmation), and the
  latest events.

``n`` shows what the selected thing is connected to, on any tab: its neighbors, grouped by relation, opened a hop at a
time (``v`` draws them), and ``esc`` goes back. ``g`` does the same for any reference (an id, ``source:key`` or
``scheme=value``). ``1``-``6`` switch tabs, ``N`` lists the namespaces to switch to, ``r`` refreshes, ``?`` shows the keys and ``q``
quits.

Everything goes through :class:`lattice.client.Lattice`, like the scripting commands, and draws with the same Rich
views (:mod:`lattice.console`), so the console and the commands always agree. Lattice's calls run in worker
threads, so the screen never waits on a resolve. Built on `Textual <https://textual.textualize.io>`_; it runs in
any terminal and over SSH.

The console writes only what a person decides: decisions and edits by hand (and undoing them), and records split off. Sources, ontologies and syncs come from the scripting commands or the API.
"""
from __future__ import annotations

import copy
import functools
import getpass
import io
import itertools
import json
from collections.abc import Iterable
from typing import Any, ClassVar

from rich.console import Console, Group
from rich.style import Style
from rich.text import Text
from textual import events, on, work
from textual.worker import get_current_worker
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, ScrollableContainer, Vertical, VerticalScroll
from textual.geometry import Region
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import DataTable, Footer, Input, OptionList, Static, TabbedContent, TabPane, Tree
from textual.widgets.option_list import Option

from . import console as C
from . import drawing as D
from .client import LatticeError
from .console import ACCENT, ACCENT_SOFT, CANVAS, LINE, PANEL
from .switcher import Switching, Top
from .tui_edit import Choices, Upkeep, undo_view
from .edit_views import change_words

# The shared areed145 dark tokens as a Textual theme, so Textual's own parts (the footer's keys, the tab underline,
# inputs and scrollbars) match the rest of the screen.
THEME = Theme(name="areed145-dark", dark=True, primary=ACCENT, secondary=ACCENT, accent=ACCENT, foreground=C.INK,
              background=CANVAS, surface=PANEL, panel=PANEL, success=C.GOOD, warning=C.WARN, error=C.BAD,
              variables={"block-cursor-background": ACCENT_SOFT, "block-cursor-foreground": C.INK,
                         "footer-key-foreground": ACCENT, "border": LINE, "border-blurred": LINE})
SORTS = ["score", "uncertain", "impact", "oldest"]
FILTER_KEYS = {"kind": "kind", "source": "source", "identifier": "identifier", "id": "identifier", "band": "band",
               "match": "match", "min": "min_score", "max": "max_score", "sort": "sort"}
TABS = ["home", "things", "tree", "review", "ontology", "history"]
MOVED = {"entities": "things", "neighbors": "things", "queue": "review", "issues": "review"}    # tabs there used to be
PANES = {"#ents": "#entview", "#htree": "#treeside", "#nbrs": "#nbrside"}      # the lists with a pane that numbers a thing's records
FOCUS = {"home": "#home-scroll", "things": "#ents", "tree": "#htree", "review": "#qtable",
         "ontology": "#onto-scroll", "history": "#decs"}

HELP = f"""[b {ACCENT}]Keys[/]

  [b]1-6[/]          Home, Things, Tree, Review, Ontology, History
  [b]\\[ ][/]          the tab before, the tab after
  [b]↑ ↓ PgUp PgDn[/] move in the list
  [b]enter[/]        jump to the detail pane (tab or esc to come back)
  [b]g[/]            go to a thing: an id, source:key or scheme=value
  [b]n[/]            what the selected thing connects to; [b]esc[/] back
  [b]v[/]            the same as a drawing: a map of the hierarchy on Tree, one
               thing and what it connects to on Things; again for the list
  [b]N[/]            another namespace, from a list
  [b]B[/]            the web page
  [b]r[/]            refresh now
  [b]0[/]            go to another piece of Ops OS, when it is set up

  [b {ACCENT}]Things[/]
  [b]/[/]            search: words in the name, kind=tag source=erp
  [b]c[/]            only joins whose sources disagree (and back)
  [b]+[/]            a new thing, one that no source knows
  [b]space[/]        mark it; [b]e[/] then changes every marked thing at once
  [b]m[/]            mark all that the search finds (and none again)
  [b]w[/]            what was retired by hand, and the way back

  [b {ACCENT}]The selected thing[/] (on any tab)
  [b]e[/]            change it: its values, its relations, or retire it
  [b]u[/]            undo the last change made that way
  [b]x[/]            split a record off (its number or source:key)
  [b]j[/] / [b]a[/]        join with / keep apart from another thing, for good

  [b {ACCENT}]Tree[/] and [b {ACCENT}]what a thing connects to[/]
  [b]→[/] or [b]enter[/]   open a level;  [b]←[/]  close it
  [b]h[/]            the next hierarchy
  [b]v[/]            a drawing instead of the list, and back; the arrow keys
               or a click pick a thing on it. On a map [b]t[/] is the
               next top; on one thing [b]enter[/] goes on to the one picked.
               On Ontology it is the grid of what connects to what

  [b {ACCENT}]Review[/]
  [b]s[/] same thing   [b]d[/] different   [b]k[/] skip   [b]u[/] undo
  [b]/[/]            filter: kind=tag source=ner band=high id=description
               min=0.8 sort=impact
  [b]o[/]            order: score, uncertain, impact, oldest
  [b]i[/]            the issues, and the suggestions again

  [b {ACCENT}]History[/]
  [b]z[/]            take the highlighted decision or edit back (asks
               first)

  [b]?[/] this help    [b]q[/] quit

[dim]press any key[/]"""


MARKS_MAX = 10000               # things marked at once: a move takes two changes for each, and one edit takes 20,000
MAP_CHILDREN, MAP_THINGS = 100, 1500      # how much of a hierarchy a map reads: children of one thing, and in all
NARROW = 70                     # columns: a phone's screen has about 48

# the tables' columns, and the ones a phone's width shows, in order: the detail below has the rest
COLUMNS = {
    "qtable": (("#", "score", "one side", "kind", "the other", "kind ", "evidence"), ("score", "one side", "the other")),
    "ents": (("id", "kind", "name", "sources", "records", "disagree on"), ("name", "kind", "records")),
    "decs": (("id", "decision", "what", "with", "by", "why", "when"), ("id", "decision", "what", "with")),
}


READS = itertools.count(1)


def bg(**kw):
    """@work(thread=True) that also notes the namespace the worker started in, and its place among them, for LatticeTUI.post"""
    def wrap(fn):
        @functools.wraps(fn)
        def run(self, *a, **k):
            worker = get_current_worker()
            worker._lattice_ns, worker._lattice_n = self.lt.ns, next(READS)
            return fn(self, *a, **k)
        return work(thread=True, **kw)(run)
    return wrap


def paint(renderable: Any, width: int) -> Text:
    """Render a Rich renderable into styled Text that any Textual widget can show, at a given width."""
    buf = io.StringIO()
    con = Console(file=buf, width=max(40, width), force_terminal=True, color_system="truecolor", highlight=False,
                  markup=False)              # brackets in the data are only text
    con.print(renderable)
    return Text.from_ansi(buf.getvalue().rstrip("\n"))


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


def parse_search(text: str) -> dict:
    """'pump kind=equipment source=erp' -> entity search arguments; bare words are the name"""
    out: dict = {}
    words = []
    for tok in text.split():
        k, eq, v = tok.partition("=")
        if eq and k.lower() in ("kind", "source"):
            out[k.lower()] = v
        elif eq:
            raise ValueError(f"{k}: kind or source (bare words search the name)")
        else:
            words.append(tok)
    if words:
        out["q"] = " ".join(words)
    return out


def parse_value(v: str):
    """a value typed by hand: JSON when it parses as a number, true/false, null, a list or a mapping; otherwise the
    text as given"""
    try:
        x = json.loads(v)
    except ValueError:
        return v
    return x if not isinstance(x, str) else v


def split_off(lt, e: dict, ref: str, by: str, why: str) -> dict:
    """split one record off an entity, like the page's "Not this thing": apart from each of the others, as one
    decision that one undo takes back"""
    members = [m["ref"] for m in e.get("members") or []]
    if ref not in members:
        raise ValueError(f"{ref} isn't one of {e['id']}'s records: {', '.join(members)}")
    if len(members) < 2:
        raise ValueError(f"{e['id']} has only one record: there's nothing to split it from")
    return lt.split(e["id"], ref, by=by, why=why)


# ---------------------------------------------------------------------------------------------- widgets

class Panel(Static):
    """A Static that re-renders its Rich view at its own width (on resize too)."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._make = None
        self.plain = ""                       # what it shows, as plain text

    def show(self, make) -> None:
        """make: a view, or a function of the width that returns one"""
        self._make = make if callable(make) else (lambda w, v=make: v)
        self._paint()

    def _paint(self) -> None:
        if self._make is None:
            return
        w = (self.size.width or self.app.size.width) - 1
        try:
            t = paint(self._make(w), w)
        except Exception as e:  # keep the console up whatever one panel does
            t = Text(f"could not draw this: {type(e).__name__}: {e}", style=C.BAD)
        self.plain = t.plain
        self.update(t)

    def on_resize(self) -> None:
        self._paint()


class Ask(ModalScreen[str]):
    """one line of input: enter answers, esc cancels (None)"""
    BINDINGS = [Binding("escape", "dismiss(None)", "cancel")]
    DEFAULT_CSS = f"""
    Ask {{ align: center middle; background: {CANVAS} 60%; }}
    Ask > Vertical {{ width: 86; max-width: 96%; height: auto; padding: 1 2; background: {PANEL}; border: round {ACCENT}; }}
    Ask Static {{ margin-bottom: 1; }}
    """

    def __init__(self, prompt: str, placeholder: str = "", value: str = ""):
        super().__init__()
        self.prompt, self.placeholder, self.value = prompt, placeholder, value

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.prompt, markup=False)
            yield Input(value=self.value, placeholder=self.placeholder, id="ask")

    @on(Input.Submitted)
    def done(self, ev: Input.Submitted) -> None:
        self.dismiss(ev.value.strip())


class Namespaces(ModalScreen[str | None]):
    """The namespaces to show. Gives the one picked, by Enter or a tap, or None."""
    DEFAULT_CSS = f"""
    Namespaces {{ align: center middle; background: {CANVAS} 60%; }}
    Namespaces > Vertical {{ width: 64; max-width: 96%; height: auto; max-height: 90%; padding: 1 2; background: {PANEL};
                             border: round {ACCENT}; }}
    Namespaces OptionList {{ height: auto; max-height: 100%; margin: 1 0; padding: 0; border: none; background: {PANEL}; }}
    Namespaces OptionList:focus {{ border: none; }}
    """
    BINDINGS: ClassVar = [Binding("escape,q,N", "leave", "close")]

    def __init__(self, rows: list[dict], here: str):
        super().__init__()
        self.rows, self.here = rows, here

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text("Show the namespace", style=f"bold {ACCENT}"))
            yield OptionList(*(self._row(r) for r in self.rows))
            yield Static(Text("enter or a tap; esc stays here", style="dim"))

    def _row(self, r: dict) -> Option:
        label = r.get("label")
        says = [label] if label and label != r["name"] else []
        says += [f"{r['entities']:,} {'entity' if r['entities'] == 1 else 'entities'}"] if "entities" in r else []
        return Option(Text.assemble(("● " if r["name"] == self.here else "  ", ACCENT), (r["name"], "bold"),
                                    ("  " + " · ".join(says), "dim")), id=r["name"])

    def on_mount(self) -> None:
        names = [r["name"] for r in self.rows]
        rows = self.query_one(OptionList)
        rows.highlighted = names.index(self.here) if self.here in names else 0
        rows.focus()

    @on(OptionList.OptionSelected)
    def _picked(self, ev: OptionList.OptionSelected) -> None:
        self._leave(ev.option.id)

    def action_leave(self) -> None:
        self._leave(None)

    def _leave(self, name: str | None) -> None:
        if self.is_current:                       # a second key can be waiting behind the one that closed it
            self.dismiss(name)


class HelpScreen(ModalScreen):
    DEFAULT_CSS = f"""
    HelpScreen {{ align: center middle; background: {CANVAS} 60%; }}
    HelpScreen > VerticalScroll {{ width: 74; max-width: 96%; height: auto; max-height: 90%; padding: 1 3; background: {PANEL};
                                   border: round {ACCENT}; }}
    """

    def compose(self) -> ComposeResult:
        yield VerticalScroll(Static(HELP))

    def on_key(self, event) -> None:
        if event.key not in ("up", "down", "pageup", "pagedown"):
            event.stop()
            self.dismiss()

    def on_click(self) -> None:
        self.dismiss()


class ConfirmScreen(ModalScreen[bool]):
    """A yes/no question: ``y`` answers yes, any other key no."""
    DEFAULT_CSS = f"""
    ConfirmScreen {{ align: center middle; background: {CANVAS} 60%; }}
    ConfirmScreen > VerticalScroll {{ width: 86; max-width: 98%; height: auto; padding: 1 3 0 3; background: {PANEL}; }}
    ConfirmScreen > .answer {{ width: 86; max-width: 98%; height: 2; padding: 0 3; background: {PANEL}; }}
    ConfirmScreen > .plain {{ width: 70; max-width: 96%; padding: 1 3; background: {PANEL}; border: round {C.BAD}; }}
    """

    def __init__(self, question: str, view: Any = None):
        super().__init__()
        self.question, self.view = question, view

    def compose(self) -> ComposeResult:
        if self.view:
            yield VerticalScroll(Static(Group(Text(self.question), Text(""), self.view)), can_focus=False)
            yield Static(Text("y yes, any other key no", style="dim"), classes="answer")
        else:
            yield Static(Text.assemble(self.question, ("\n\ny yes, any other key no", "dim")), classes="plain")

    def on_mount(self) -> None:
        self.on_resize()

    def on_resize(self) -> None:
        for v in self.query(VerticalScroll):                  # a long view scrolls, with the answers in sight
            v.styles.max_height = max(3, self.size.height - 4)

    def on_key(self, event) -> None:
        event.stop()
        by = {"up": -1, "down": 1, "pageup": -10, "pagedown": 10}.get(event.key)
        if by and self.view:
            self.query_one(VerticalScroll).scroll_relative(y=by, animate=False)
            return
        self.dismiss(event.key == "y")


class SplashScreen(ModalScreen):
    """The ``lattice`` banner at launch; any key or ``seconds`` later it goes."""
    DEFAULT_CSS = f"""
    SplashScreen {{ align: center middle; background: {CANVAS}; }}
    SplashScreen > Static {{ width: auto; height: auto; padding: 1 4; background: {CANVAS}; }}
    """

    def __init__(self, seconds: float = 2.0):
        super().__init__()
        self.seconds = seconds

    def compose(self) -> ComposeResult:
        width = self.app.size.width
        yield Static(paint(C.banner(width=width), min(100, width - 8)))

    def on_mount(self) -> None:
        self.set_timer(self.seconds, self._close)

    def _close(self) -> None:
        if self.is_current:
            self.dismiss()

    def on_key(self, event) -> None:
        event.stop()
        self._close()

    def on_click(self) -> None:
        self._close()


class QueueTable(DataTable):
    BINDINGS = [
        Binding("s", "app.answer('same')", "same"),
        Binding("d", "app.answer('different')", "different"),
        Binding("k", "app.skip", "skip"),
        Binding("u", "app.undo", "undo"),
        Binding("slash", "app.filter", "filter"),
        Binding("o", "app.order", "order"),
        Binding("i", "app.issues", "issues"),
    ]


class IssuesPage(VerticalScroll):
    BINDINGS = [Binding("i,escape", "app.issues", "suggestions")]


class EntityTable(DataTable):
    BINDINGS = [
        Binding("slash", "app.search", "search"),
        Binding("plus", "app.new_thing", "new", show=False),       # these four are on the line of choices, as e is
        Binding("space", "app.mark", "mark", show=False),
        Binding("m", "app.mark_all", "mark all", show=False),
        Binding("c", "app.conflicts", "disagree"),
        Binding("x", "app.split", "split off"),
        Binding("w", "app.retired", "retired", show=False),
    ]


class DecisionTable(DataTable):
    BINDINGS = [Binding("z", "app.undecide", "take back", show=False)]      # on the line of choices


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


class NbrTree(OpenTree):
    BINDINGS = [Binding("escape", "app.leave_neighbors", "back")]


class DrawingView(ScrollableContainer, can_focus=True):
    """A drawing whose things can be picked, with the arrow keys or a click."""
    BINDINGS = [
        Binding("up", "step(-1)", "up", show=False),
        Binding("down", "step(1)", "down", show=False),
    ]

    def __init__(self, **kw: Any):
        super().__init__(**kw)
        self.chosen: str | None = None
        self.info: dict = {}
        self.drawing: D.Drawing | None = None

    def compose(self) -> ComposeResult:
        yield Static(classes="drawing")

    def make(self, narrow: bool) -> D.Drawing | None:
        """what there is to draw"""
        raise NotImplementedError

    @property
    def plain(self) -> str:
        return self.drawing.text.plain if self.drawing else ""

    def draw(self) -> None:
        self.drawing = self.make(self.app.size.width < NARROW)
        self.query_one(".drawing", Static).update(self.drawing.text if self.drawing else "")
        self.call_after_refresh(self._into_view)

    def _into_view(self) -> None:
        s = self.drawing.spot(self.chosen) if self.drawing else None
        if s:
            self.scroll_to_region(Region(s.col, max(0, s.row - 1), min(s.width, self.size.width), 3), animate=False)

    def on_resize(self) -> None:
        self.draw()

    def pick(self, eid: str) -> None:
        """select a thing on the drawing"""
        self.chosen = eid
        self.draw()

    def action_step(self, by: int) -> None:
        """the next thing up or down: in the same column, or any on a phone's list"""
        here = self.drawing.spot(self.chosen) if self.drawing else None
        if not self.drawing or not here:
            return
        line = [s for s in self.drawing.stops() if s.col == here.col]
        i = line.index(here) + by
        if 0 <= i < len(line):
            self.pick(line[i].id)

    def on_click(self, event: Any) -> None:
        at = event.get_content_offset(self.query_one(".drawing"))
        eid = self.drawing.at(at.x, at.y) if self.drawing and at else None
        if eid:
            self.pick(eid)


class MapView(DrawingView):
    """A hierarchy drawn as a map."""
    BINDINGS = [
        Binding("t", "app.next_top", "next top"),
        Binding("left", "out", "above", show=False),
        Binding("right,enter", "into", "below", show=False),
    ]
    top: dict | None = None                       # the tree drawn, from its top

    def show(self, top: dict | None, chosen: str | None, info: dict) -> None:
        self.top, self.chosen, self.info = top, chosen, info
        self.draw()

    def make(self, narrow: bool) -> D.Drawing | None:
        if self.top is None or self.chosen is None:
            return None
        return (D.map_narrow if narrow else D.map_wide)(self.top, self.chosen, self.info)

    def pick(self, eid: str) -> None:
        """the app says what it is, and loads what is under it if that isn't here yet"""
        super().pick(eid)
        self.app.map_picked(eid)                                # type: ignore[attr-defined]

    def action_out(self) -> None:
        if self.top and self.chosen:
            way = D.trail(self.top, self.chosen)
            if len(way) > 1:
                self.pick(way[-2])

    def action_into(self) -> None:
        if not self.top or not self.chosen or not self.drawing:
            return
        kids = [k["id"] for k in D.index(self.top)[self.chosen].get("children") or []]
        drawn = [k for k in kids if self.drawing.spot(k)]
        if drawn:
            self.pick(drawn[0])


class AroundView(DrawingView):
    """One thing, drawn with what points at it and what it points at."""
    BINDINGS = [
        Binding("escape", "app.leave_neighbors", "back"),
        Binding("enter", "go", "go on to it"),
        Binding("left", "side(-1)", "left", show=False),
        Binding("right", "side(1)", "right", show=False),
    ]
    res: dict | None = None                       # the neighbors drawn, one hop out

    def show(self, res: dict | None) -> None:
        self.res = res
        self.chosen, self.info = (res["root"], res.get("kind_info") or {}) if res else (None, {})
        self.draw()

    def make(self, narrow: bool) -> D.Drawing | None:
        if self.res is None or self.chosen is None:
            return None
        return (D.around_narrow if narrow else D.around_wide)(self.res, self.chosen, self.info)

    def pick(self, eid: str) -> None:
        super().pick(eid)
        self.app.around_picked(eid)                             # type: ignore[attr-defined]

    def action_step(self, by: int) -> None:
        """up or down the same side; on a phone's list, any"""
        here = self.drawing.spot(self.chosen) if self.drawing else None
        if self.drawing and here:
            line = [s for s in self.drawing.stops() if self._side(s) == self._side(here)]
            i = line.index(here) + by
            if 0 <= i < len(line):
                self.pick(line[i].id)

    def _side(self, s: D.Spot) -> int:
        """-1 for the left of the thing drawn, 0 for itself, 1 for the right; all one side when it is a list"""
        me = self.drawing.spot(self.res["root"]) if self.drawing and self.res else None
        if me is None or me.col == s.col and me.id != s.id or self.app.size.width < NARROW:
            return 0
        return (s.col > me.col) - (s.col < me.col)

    def action_side(self, by: int) -> None:
        """across: from one side to the thing itself, to the other side"""
        here = self.drawing.spot(self.chosen) if self.drawing else None
        if not self.drawing or not here:
            return
        line = [s for s in self.drawing.stops() if self._side(s) == self._side(here) + by]
        if line:
            self.pick(min(line, key=lambda s: abs(s.row - here.row)).id)

    def action_go(self) -> None:
        if self.chosen and self.res and self.chosen != self.res["root"]:
            self.app.load_neighbors(self.chosen)                # type: ignore[attr-defined]


# ---------------------------------------------------------------------------------------------- the console

class LatticeTUI(Switching):
    TITLE = "lattice"
    ENABLE_COMMAND_PALETTE = False
    CSS = f"""
    Screen {{ background: {CANVAS}; }}
    Header {{ background: {PANEL}; color: {ACCENT}; }}
    Footer {{ background: {PANEL}; }}
    TabbedContent {{ height: 1fr; }}
    Tabs {{ background: {PANEL}; }}
    TabPane {{ padding: 0; }}
    DataTable {{ height: auto; max-height: 45%; background: {CANVAS}; border: round {LINE}; }}
    DataTable:focus {{ border: round {ACCENT}; }}
    DataTable > .datatable--header {{ background: {PANEL}; color: {C.INK}; text-style: bold; }}
    DataTable > .datatable--cursor {{ background: {ACCENT_SOFT}; }}
    Tree {{ background: {CANVAS}; border: round {LINE}; }}
    Tree:focus {{ border: round {ACCENT}; }}
    .choices {{ height: auto; padding: 0 1; background: {PANEL}; }}
    .head {{ height: auto; padding: 0 1; }}
    .detail {{ height: 1fr; border: round {LINE}; background: {CANVAS}; padding: 0 1; }}
    .detail:focus-within {{ border: round {ACCENT}; }}
    .page {{ height: 1fr; border: round {LINE}; padding: 0 1; }}
    .page:focus {{ border: round {ACCENT}; }}
    #htree, #nbrs {{ width: 45%; }}
    #map, #around {{ height: 1fr; border: round {LINE}; padding: 0 1; }}
    #map:focus, #around:focus {{ border: round {ACCENT}; }}
    #needs {{ height: auto; margin-bottom: 1; }}
    .drawing {{ width: auto; height: auto; }}
    #map-caption {{ height: auto; max-height: 40%; padding: 0 2; }}
    #links {{ height: 1fr; max-height: 100%; }}
    #links > .datatable--fixed {{ background: {PANEL}; }}
    .-narrow #links, .-wide #links-scroll {{ display: none; }}
    #grid, #mapping, #nbr-listing, #drawn, #issues-scroll {{ display: none; }}
    .-narrow TabPane > Horizontal {{ layout: vertical; }}
    .-narrow #htree, .-narrow #nbrs {{ width: 100%; height: 45%; }}
    #status {{ height: auto; max-height: 3; padding: 0 1; background: {PANEL}; color: {C.DIM}; }}
    """
    HORIZONTAL_BREAKPOINTS: ClassVar = [(0, "-narrow"), (NARROW, "-wide")]
    BINDINGS = [
        Binding("q", "quit", "quit"),
        Binding("question_mark", "help", "keys"),
        Binding("1", "tab('home')", "home", show=False),      # the number is on the tab
        Binding("2", "tab('things')", "things", show=False),
        Binding("3", "tab('tree')", "tree", show=False),
        Binding("4", "tab('review')", "review", show=False),
        Binding("5", "tab('ontology')", "ontology", show=False),
        Binding("6", "tab('history')", "history", show=False),
        Binding("left_square_bracket", "step(-1)", "tab before", show=False),
        Binding("right_square_bracket", "step(1)", "tab after", show=False),
        Binding("g", "goto", "go to"),
        Binding("n", "neighbors", "neighbors", show=False),
        Binding("N", "namespaces", "namespace", show=False),   # these four are on the line of choices
        Binding("h", "next_hierarchy", "hierarchy", show=False),
        Binding("v", "view", "list or drawing", show=False),
        Binding("r", "refresh", "refresh"),
        Binding("e", "edit", "change", show=False),       # these act on the selected thing, on any tab
        Binding("u", "undo_edit", "undo", show=False),              # on Review, u undoes the last answer
        Binding("x", "split", "split off", show=False),
        Binding("j", "pair('same')", "join with", show=False),
        Binding("a", "pair('different')", "keep apart", show=False),
    ]

    def __init__(self, lt, by: str = "", refresh: float = 30.0, splash: bool = True,
                 namespaces: list[str] | None = None, tab: str = "home"):
        super().__init__()
        self.first_tab = MOVED.get(tab, tab)
        self.issuing = tab == "issues"            # the Review tab shows the issues, not the suggestions
        self.connected = False                    # the Things tab shows one thing's neighbors, not the list
        self.pressed_on = ""                      # the tab that was open when the mouse or a finger went down
        self.came_from = "things"                 # the tab they were opened on, which esc goes back to
        self.narrow: bool | None = None           # what the tables' columns were last laid out for
        self.register_theme(THEME)
        self.theme = THEME.name
        self.lt = lt
        self.switch_base = getattr(lt, "url", None) or self.switch_base
        self.by = by or _user()
        self.every, self.splash = refresh, splash
        self.namespaces = list(namespaces or ([lt.ns] if lt.ns and lt.ns != "-" else []))
        self.about: dict[str, dict] = {}          # what the service says of each namespace: its label, how many entities
        self.filters: dict = {}
        self.sort = "score"
        self.items: list[dict] = []
        self.queue: dict = {}                     # the review queue as it was last read
        self.issue_count = 0
        self.needs: list = []                     # what Home says needs a look
        self.unread = "reading"                   # why Home doesn't know that, or "" when it does
        self.answered: dict[str, int] = {}        # by kind of read, the last one that was answered
        self.failed: dict[str, str] = {}          # the lists whose last read failed, and why
        self.skipped: set = set()
        self.undo_stack: list[dict] = []
        self.search: dict = {}
        self.conflicts_only = False
        self.ents: list[dict] = []
        self.found = 0                            # how many things there are to list
        self.decs: list[dict] = []                # what people decided and edited, newest first
        self.up = Upkeep(self)                    # what they change by hand
        self.marks: dict[str, dict] = {}          # the things marked on the Things tab, by id
        self.hiers: list[dict] = []
        self.hier: str | None = None
        self.mapping = False                      # the Tree tab shows the map, not the list
        self.gridding = False                     # the Ontology tab shows what connects to what, not the description
        self.con: tuple[dict, dict] = ({}, {})                     # that, as it was last read, and its kinds' colors
        self.drawn = False                        # the neighbors are a drawing, not a list
        self.tops: list[str] = []                 # the hierarchy's tops, for the map's next one
        self.selected: str | None = None          # what n, e, x and j act on: the open tab's pick, else the last one
        self.records: dict[str, tuple[str, list[str]]] = {}      # each pane's thing and its records, as numbered there
        self.picks: dict[str, str] = {}           # each list's and drawing's own pick, open or not
        self.focus_id: str | None = None          # the neighbors screen's root

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield Top(icon="")
        with TabbedContent(initial=self.first_tab, id="tabs"):
            with TabPane("1 Home", id="home"):
                yield Choices(classes="choices")
                with VerticalScroll(id="home-scroll", classes="page"):
                    yield Static(id="needs")      # not a Panel: what that draws can't hold links
                    yield Panel(id="home-panel")
            with TabPane("2 Things", id="things"):
                yield Choices(classes="choices")
                with Vertical(id="ent-listing"):
                    yield Static(id="ehead", classes="head")
                    yield EntityTable(id="ents", cursor_type="row")
                    with VerticalScroll(classes="detail", id="ent-scroll"):
                        yield Panel(id="entview")
                with Horizontal(id="nbr-listing"):
                    yield NbrTree("neighbors", id="nbrs")
                    with VerticalScroll(classes="detail", id="nbr-scroll"):
                        yield Panel(id="nbrside")
                with Vertical(id="drawn"):
                    yield AroundView(id="around")
                    yield Static(id="around-caption", classes="head")
            with TabPane("3 Tree", id="tree"):
                yield Choices(classes="choices")
                with Horizontal(id="listing"):
                    yield OpenTree("hierarchy", id="htree")
                    with VerticalScroll(classes="detail", id="tree-scroll"):
                        yield Panel(id="treeside")
                with Vertical(id="mapping"):
                    yield Static(id="map-head", classes="head")
                    yield MapView(id="map")
                    yield Static(id="map-caption")
            with TabPane("4 Review", id="review"):
                yield Choices(classes="choices")
                with Vertical(id="pairs"):
                    yield Static(id="qhead", classes="head")
                    yield QueueTable(id="qtable", cursor_type="row")
                    with VerticalScroll(classes="detail", id="pair-scroll"):
                        yield Panel(id="pairview")
                with IssuesPage(id="issues-scroll", classes="page"):
                    yield Panel(id="issues-panel")
            with TabPane("5 Ontology", id="ontology"):
                yield Choices(classes="choices")
                with VerticalScroll(id="onto-scroll", classes="page"):
                    yield Panel(id="onto")
                with Vertical(id="grid"):
                    yield DataTable(id="links", cursor_type="cell", fixed_columns=1)
                    with VerticalScroll(id="links-scroll", classes="page"):
                        yield Panel(id="links-list")
                    yield Static(id="links-words", classes="head")
            with TabPane("6 History", id="history"):
                yield Choices(classes="choices")
                with Vertical():
                    yield DecisionTable(id="decs", cursor_type="row")
                    with VerticalScroll(classes="detail", id="events-scroll"):
                        yield Panel(id="events-panel")
        yield Static(id="status")
        yield Footer(show_command_palette=False)

    def on_mount(self) -> None:
        self.sub_title = self.where
        self._lay_out(self.size.width)
        self.query_one("#htree", Tree).show_root = False
        self.query_one("#nbrs", Tree).show_root = False
        self.say("connecting")
        if self.is_web:                           # a page starts without the focus, and the footer would hide the list's keys
            self.call_after_refresh(setattr, self, "app_focus", True)
        self._show_issues(self.issuing)
        self.action_refresh()
        if self.every:
            self.set_interval(self.every, self._refresh_quietly)
        self.query_one(self.main_of(self.first_tab)).focus()
        if self.splash:
            self.push_screen(SplashScreen(), self._splash_gone)

    def _splash_gone(self, _: Any) -> None:
        self.call_after_refresh(self.refresh_bindings)          # check_action put the footer's keys to sleep

    @property
    def where(self) -> str:
        """the namespace, and the address, which a browser already shows"""
        return self.lt.ns if self.is_web else f"{self.lt.ns}  ·  {self.lt.url}"

    def on_resize(self, event) -> None:
        self._lay_out(event.size.width)
        self.call_after_refresh(self._choices)

    def _lay_out(self, width: int) -> None:
        """the tables' columns for this width, and their rows again when that changed them"""
        narrow = width < NARROW
        if narrow == self.narrow:
            return
        self.narrow = narrow
        main = self.screen_stack[0]
        fill = {"qtable": self._queue_rows, "ents": self._entity_rows, "decs": self._decision_rows}
        for name in COLUMNS:
            t = main.query_one(f"#{name}", DataTable)
            row = t.cursor_row
            fill[name]()                          # the rows it already has, on the same one: nothing moves under the reader
            t.move_cursor(row=row)

    def _fill(self, table: str, rows: list[tuple[str, list]]) -> None:
        """a table's rows anew, each its key and every column's cell: with the columns this width shows, but not one that is
        empty in every row"""
        wide, few = COLUMNS[table]
        columns = [(c, wide.index(c)) for c in (few if self.narrow else wide)]
        columns = [(c, i) for c, i in columns if not rows or any(str(cells[i]) for _, cells in rows)]
        t = self.screen_stack[0].query_one(f"#{table}", DataTable)
        t.clear(columns=True)
        t.add_columns(*(c for c, _ in columns))
        for key, cells in rows:
            t.add_row(*(cells[i] for _, i in columns), key=key)

    def post(self, fn, *args) -> None:
        """From a worker: run fn(*args) on the screen, unless the namespace changed (or the worker was replaced)
        since the worker started, so a slow answer never paints over a newer one."""
        worker = get_current_worker()
        ns = getattr(worker, "_lattice_ns", None)
        if worker.is_cancelled:
            return

        def go():
            if not worker.is_cancelled and (ns is None or ns == self.lt.ns):     # again: it can be replaced meanwhile
                self.answered[worker.group] = getattr(worker, "_lattice_n", 0)
                fn(*args)
        self.call_from_thread(go)

    def show_in(self, panel: str, view: Any) -> None:
        """for post: finds the panel when it shows the view, as a worker that outlives the screen would find none"""
        self.query_one(panel, Panel).show(view)

    def post_error(self, fn, *args) -> None:
        """From a worker whose read failed: run fn(*args) unless the namespace changed since, or a later read of the same was
        answered. Unlike an answer it also counts when a refresh has replaced the worker: a server that hangs would
        otherwise never be said to."""
        worker = get_current_worker()
        ns, n = getattr(worker, "_lattice_ns", None), getattr(worker, "_lattice_n", 0)

        def go():
            if (ns is None or ns == self.lt.ns) and self.answered.get(worker.group, 0) <= n:
                fn(*args)
        self.call_from_thread(go)

    def say(self, msg: str, style: str = "") -> None:
        name = Style.parse(f"bold {ACCENT}")
        others = self.others()
        if others:                                # a phone has no N: a tap on the name does the same
            name += Style(meta={"@click": "app.namespaces"})
        line = Text.assemble((self.lt.ns + (" ▾" if others else ""), name), ("  ·  ", C.DIM), (msg, style or C.DIM))
        self.query_one("#status", Static).update(line)

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        if len(self.screen_stack) > 1 and action != "quit":
            return False  # the main screen's keys sleep while a dialog is open
        tabs = self.query("#tabs")                # none before the first screen is laid out
        tab = tabs.first(TabbedContent).active if tabs else ""
        needs = {"namespaces": self.others(), "next_hierarchy": tab == "tree" and len(self.hiers) > 1,
                 "view": tab in ("things", "tree", "ontology"), "answer": self.items, "skip": self.items, "undo": self.undo_stack, "undecide": self.decs}
        if action in needs and not needs[action]:
            return False                          # there is nothing for it to act on, so it doesn't show
        return super().check_action(action, parameters)

    def _summary(self) -> None:
        """the status line of a tab that was just opened, or of Home when it was read: an error stays until a read works"""
        if self.unread:
            self.say(self.unread, C.DIM if self.unread == "reading" else C.BAD)
        elif self.failed:                         # its page still shows what was read before
            self.say("; ".join(f"{what}: {why}" for what, why in self.failed.items()), C.BAD)
        elif self.query_one("#tabs", TabbedContent).active == "home":
            n = len(self.needs)
            self.say(f"{n} thing{'s' * (n != 1)} to look at" if n else "nothing needs you")
        else:
            self.say("? shows every key")

    def _list_read(self, what: str, error: str = "") -> None:
        """remember why a list couldn't be read, until it can"""
        if error:
            self.failed[what] = error
        elif self.failed.pop(what, None) is None:
            return
        self._summary()

    def action_look(self, name: str) -> None:
        """open what a line on Home is about: the suggestions, or the issues"""
        if self.filters and name == "suggestions":  # it could hide the very pairs the line is about
            self.filters = {}
            self.load_queue()
        self._show_issues(name == "issues")
        self.open_tab("review")

    def action_step(self, by: int) -> None:
        tabs = list(FOCUS)
        self.open_tab(tabs[(tabs.index(self.query_one("#tabs", TabbedContent).active) + by) % len(tabs)])

    def action_tab(self, name: str) -> None:
        """open a tab; its key again, on the tab itself, goes back to its list"""
        if name == self.query_one("#tabs", TabbedContent).active:
            if name == "things":
                self.set_connected(False)
            elif name == "review":
                self._show_issues(False)
        self.open_tab(name)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self.pressed_on = self.query_one("#tabs", TabbedContent).active if len(self.screen_stack) == 1 else ""

    @on(events.Click, "ContentTab")
    def _tab_tapped(self, event: events.Click) -> None:
        """a tap on the open tab does what its key does: no other event says so"""
        if self.pressed_on and event.widget is self.query_one("#tabs", TabbedContent).get_tab(self.pressed_on):
            self.action_tab(self.pressed_on)

    def open_tab(self, name: str) -> None:
        self.query_one("#tabs", TabbedContent).active = name
        self._own_pick()                          # now: the next key can come before the tab says it opened
        self.query_one(self.main_of(name)).focus()

    def main_of(self, tab: str | None) -> str:
        """what a tab's keys go to: the Tree tab's map while it is drawn, a thing's neighbors while they are open, and
        the issues while they are"""
        if tab == "things" and self.connected:
            return "#around" if self.drawn else "#nbrs"
        if tab == "review" and self.issuing:
            return "#issues-scroll"
        if tab == "ontology" and self.gridding:
            return "#links-scroll" if self.narrow else "#links"
        return "#map" if tab == "tree" and self.mapping else FOCUS.get(tab or "", "#home-scroll")

    def shown(self) -> str:
        """what the open tab's keys go to"""
        return self.main_of(self.query_one("#tabs", TabbedContent).active)

    def _picked(self, where: str, eid: str | None) -> None:
        """a list or a drawing shows a thing (None: nothing). The keys act on it only while that one is open, because
        the others fill behind it"""
        if eid:
            self.picks[where] = eid
        else:
            self.picks.pop(where, None)
        self._own_pick()

    def _own_pick(self) -> None:
        """the keys act on what the open tab shows; a tab with nothing picked leaves them on the last thing"""
        self.selected = self.picks.get(self.shown(), self.selected)
        self._choices()

    # ------------------------------------------------------------------ the line of choices
    def choices(self) -> list[Text]:
        """what can be chosen on the open tab, each with its key, what it does and what is chosen now"""
        tab = self.query_one("#tabs", TabbedContent).active
        out = []

        def add(key: str, says: str, *options: tuple[str, bool, str]) -> None:
            out.append(C.choice(key, says, *options))

        if self.others():
            add("N", "Namespace", (f"{self.lt.ns} ▾", True, "app.namespaces"))
        if tab == "tree" and self.hiers:
            if len(self.hiers) > 1:
                add("h", "Hierarchy", *((h["label"], h["name"] == self.hier, f"app.hierarchy({h['name']!r})") for h in self.hiers))
            add("v", "Show as", ("List", not self.mapping, "app.view" if self.mapping else ""),
                ("Map", self.mapping, "" if self.mapping else "app.view"))
        if tab == "ontology":
            add("v", "Show as", ("Description", not self.gridding, "app.view" if self.gridding else ""),
                ("What connects to what", self.gridding, "" if self.gridding else "app.view"))
        listing = tab == "things" and not self.connected
        if listing and self.marks:
            add("e", "", (f"Change the {len(self.marks):,} marked", False, "app.edit"))
        elif tab in ("things", "tree") and self.selected:
            add("e", "", ("Change or retire it", False, "app.edit"))
        if listing:
            add("+", "", ("Add a thing", False, "app.new_thing"))
            if self.ents:
                add("space", "", ("Mark it", False, "app.mark"))
                add("m", "", ("Mark all found", False, "app.mark_all"))
            add("w", "", ("What was retired", False, "app.retired"))
        if tab in ("things", "tree") and self.up.made:
            add("u", "", ("Undo the last change", False, "app.undo_edit"))
        if tab == "history" and self.decs:
            add("z", "", ("Take the highlighted one back", False, "app.undecide"))
        if tab == "things" and self.connected:
            add("v", "Show as", ("List", not self.drawn, "app.view" if self.drawn else ""),
                ("Drawing", self.drawn, "" if self.drawn else "app.view"))
            add("esc", "", ("Back", False, "app.leave_neighbors"))
        elif tab in ("things", "tree") and self.selected:
            add("n", "", ("What it connects to", False, "app.neighbors"))
            if tab == "things":
                add("v", "", ("Draw it", False, "app.view"))
        return out

    def _choices(self) -> None:
        """draw the line of choices"""
        tab = self.query_one("#tabs", TabbedContent).active
        choices = self.choices()
        line = self.query_one(f"#{tab} > .choices", Static)
        line.display = bool(choices)
        line.update(C.choice_lines(choices, self.size.width - 2))

    def action_view(self) -> None:
        """v on every tab: what it shows as a drawing, and as a list again"""
        tab = self.query_one("#tabs", TabbedContent).active
        if tab == "tree":
            self.action_map()
        elif tab == "ontology":
            self.gridding = not self.gridding
            self.query_one("#onto-scroll").display = not self.gridding
            self.query_one("#grid").display = self.gridding
            self.open_tab("ontology")
        elif self.connected:
            self.action_around()
        elif self.selected:                       # from the list of things, straight to the drawing of one
            self.set_drawn(True)
            self.action_neighbors()

    def action_detail(self) -> None:
        tab = self.query_one("#tabs", TabbedContent).active
        target = {"review": "#pair-scroll", "things": "#nbr-scroll" if self.connected else "#ent-scroll",
                  "history": "#events-scroll", "tree": "#tree-scroll"}.get(tab)
        if target:
            self.query_one(target).focus()

    @on(TabbedContent.TabActivated)
    def _tab_activated(self, ev: TabbedContent.TabActivated) -> None:
        pane = ev.pane.id if ev.pane is not None else None
        target = self.main_of(pane) if pane in FOCUS else None
        if self.is_web and pane:
            self.open_url(f"#{pane}", new_tab=False)       # the page puts it in its address (static/terminal.html)
        self._own_pick()
        self._summary()
        if target in ("#map", "#around"):         # it may have been hidden while the window changed size
            self.query_one(target, DrawingView).draw()
        if target and not (self.focused and ev.pane in self.focused.ancestors):
            self.query_one(target).focus()

    @on(DataTable.RowSelected)
    def _row_selected(self, ev: DataTable.RowSelected) -> None:
        self.action_detail()

    def on_key(self, event) -> None:
        if event.key == "escape" and len(self.screen_stack) == 1:
            self.open_tab(self.query_one("#tabs", TabbedContent).active)

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def _refresh_quietly(self) -> None:           # not _auto_refresh: Textual keeps an attribute of that name, None
        if len(self.screen_stack) > 1:
            return
        busy = {w.group for w in self.workers if not w.is_finished}     # a slow read goes on: another would only start it over
        for group, load in (("home", self.load_home), ("issues", self.load_issues), ("history", self.load_history)):
            if group not in busy and (group == "home" or self.lt.ns != "-"):
                load()

    def action_refresh(self) -> None:
        self.load_home()
        if self.lt.ns == "-":                     # no namespace yet: Home says how to make one
            return
        self.load_queue()
        self.load_entities(self.picks.get("#ents"))
        self.load_hierarchies()
        self.load_ontology()
        self.load_issues()
        self.load_history()
        if self.focus_id:
            self.load_neighbors(self.focus_id, again=True)

    def others(self) -> list[str]:
        """the namespaces there are to go to"""
        return [n for n in self.namespaces if n != self.lt.ns]

    def action_namespaces(self) -> None:
        if len(self.screen_stack) == 1:           # a tap comes here without check_action
            self.push_screen(Namespaces([self.about.get(n, {"name": n}) for n in self.namespaces], self.lt.ns), self.show_namespace)

    def show_namespace(self, name: str | None) -> None:
        """every tab on another namespace, with nothing of the one before"""
        self.refresh_bindings()                   # check_action put the footer's keys to sleep
        if name is None or name == self.lt.ns:
            return
        self.lt.ns = name
        self.sub_title = self.where
        self.filters, self.search, self.skipped, self.undo_stack = {}, {}, set(), []
        self.failed.clear()                       # those were the other namespace's lists
        self.selected = self.focus_id = None
        self.picks.clear()
        self.marks.clear()
        self.up.made.clear()
        self.hiers = []                           # the other namespace's: this one has no paths in them
        self.query_one(MapView).show(None, None, {})
        self.query_one("#map-head", Static).update("")
        self.query_one("#map-caption", Static).update("")
        self.query_one("#nbrs", Tree).clear()
        self.clear_pane("#nbrside", Text(""))
        self.set_drawn(False)
        self.set_connected(False, focus=True)
        self.came_from = "things"
        self.query_one(AroundView).show(None)
        self._around_words()
        self.say(f"namespace {self.lt.ns}")
        self.action_refresh()

    # ------------------------------------------------------------------ home
    @bg(exclusive=True, group="home")
    def load_home(self) -> None:
        try:
            svc = self.lt.service()
            names = [n["name"] for n in svc["namespaces"]]
            infos = []
            for n in names:
                other = copy.copy(self.lt)          # never move self.lt: other workers are using it
                other.ns = n
                infos.append(other.info())
            evs = self._latest_events(12) if self.lt.ns in names else []
        except Exception as e:  # shown, not raised: the screen stays up
            self.post_error(self._home_read, [], str(e))
            return
        mine = [i for i in infos if i["name"] == self.lt.ns]

        needs = C.attention(infos, self.lt.ns)
        self.post(self._namespaces_read, svc["namespaces"])
        self.post(self._home_read, needs)

        def view(w):
            parts = [C.status_view(self.lt.url, svc, infos, narrow=w < NARROW)]
            if len(infos) > 1 and mine and mine[0].get("sources"):
                parts += [Text(""), C.sources_table(mine[0], 24.0, narrow=w < NARROW)]
            if evs:
                parts += [Text(""), Text("Latest events", style=f"bold {C.INK}")]
                parts += [C.event_line(ev) for ev in evs]
            if not names:
                parts += [Text(""), Text("Load a first source with `lattice sync FOLDER` or `lattice push`, then press r.",
                                         style=C.DIM)]
            elif len(names) > 1:
                parts += [Text(""), Text(f"Showing {self.lt.ns}: N, or its name at the bottom, for another namespace.",
                                         style=C.DIM)]
            return Group(*parts)
        self.post(self.show_in, "#home-panel", view)

    def _namespaces_read(self, rows: list[dict]) -> None:
        self.namespaces, self.about = [r["name"] for r in rows], {r["name"]: r for r in rows}
        self.refresh_bindings()
        self._choices()                           # N is there once there is another

    def _home_read(self, needs: list, unread: str = "") -> None:
        said, self.unread = self.unread, unread
        if not unread:
            self.needs = needs
            self.query_one("#needs", Static).update(C.looks(needs))
        if unread or said or self.query_one("#tabs", TabbedContent).active == "home":
            self._summary()

    def _latest_events(self, n: int) -> list[dict]:
        """the newest n events, oldest of them first"""
        evs: list = []
        since = 0
        while True:
            page = self.lt.events(since=since, limit=5000)
            evs = (evs + page)[-n:]
            if len(page) < 5000:
                return evs
            since = page[-1]["seq"]

    # ------------------------------------------------------------------ the queue
    @bg(exclusive=True, group="queue")
    def load_queue(self, keep: int | None = None) -> None:
        try:
            q = self.lt.queue(**self.filters, sort=self.sort, limit=500 + len(self.skipped))
        except Exception as e:
            self.post_error(self._list_read, "queue", str(e))
            return
        self.post(self._list_read, "queue")
        self.post(self._show_queue, q, keep)

    def _show_queue(self, q: dict, keep: int | None) -> None:
        self.items = [s for s in q["items"] if s["key"] not in self.skipped]
        self.queue = q
        self._queue_head()
        t = self.query_one("#qtable", DataTable)
        self._queue_rows()
        self.refresh_bindings()                   # which keys show depends on there being a pair
        if not self.items:
            self._picked("#qtable", None)
            self.query_one("#pairview", Panel).show(Text("Nothing waiting here. " + (
                "Clear the filter with / and an empty line." if self.filters else "Every suggestion is settled."), style=C.DIM))
            return
        row = min(keep or 0, len(self.items) - 1)
        t.move_cursor(row=row)
        self._picked("#qtable", self.items[row]["a"])
        self.show_pair(self.items[row])

    def _queue_head(self) -> None:
        """how many wait and how they split, and the issues that are a key away"""
        q = self.queue
        if not q:
            return
        head = [Text.assemble(("Review queue", f"bold {C.INK}"), (f"   {q['open']} open", ACCENT),
                              (f"   {q['total']} match" if self.filters else "", C.INK),
                              ("   " + " ".join(f"{k}={v}" for k, v in self.filters.items()) if self.filters else "", C.DIM),
                              (f"   by {self.sort}", C.DIM), (f"   {len(self.skipped)} skipped" if self.skipped else "", C.DIM))]
        f = q.get("facets") or {}
        head += [C.facet_line(d, f.get(d) or {}, self.filters.get(d)) for d in ("band", "kind", "source") if f.get(d)]
        if n := self.issue_count:
            head.append(Text(f"{n} issue{'s' * (n != 1)}: i shows {'them' if n != 1 else 'it'}", style=C.WARN))
        self.query_one("#qhead", Static).update(Group(*head))

    def _queue_rows(self) -> None:
        rows = []
        for i, s in enumerate(self.items, 1):
            ev = "; ".join(f"{r['identifier']} " + ("equal" if r.get("match") == "same" else f"{round((r.get('ratio') or 0) * 100)}%")
                           for r in s.get("reasons") or [])
            fit = 16 if self.narrow else 30
            rows.append((s["key"], [
                Text(str(i), style=C.DIM), Text(f"{s['score']:.2f}", style=f"bold {C.BAND_STYLE.get(s['band'], C.INK)}"),
                Text(C._fit(s.get("a_name") or s["a"], fit), style=C.INK), Text(s.get("a_kind") or "—", style=C.DIM),
                Text(C._fit(s.get("b_name") or s["b"], fit), style=C.INK), Text(s.get("b_kind") or "—", style=C.DIM),
                Text(C._fit(ev, 40), style=C.DIM)]))
        self._fill("qtable", rows)

    @on(DataTable.RowHighlighted, "#qtable")
    def _highlight(self, ev: DataTable.RowHighlighted) -> None:
        if 0 <= ev.cursor_row < len(self.items):
            self._picked("#qtable", self.items[ev.cursor_row]["a"])
            self.show_pair(self.items[ev.cursor_row])

    @bg(exclusive=True, group="pair")
    def show_pair(self, s: dict) -> None:
        try:
            a, b = self.lt.entity(s["a"]), self.lt.entity(s["b"])
        except Exception as e:  # the pair moved under us: a reload will catch up
            self.call_from_thread(self.say, f"{e}", C.WARN)
            return
        pos = f"{self.items.index(s) + 1 if s in self.items else '?'} of {len(self.items)}"
        self.post(self.show_in, "#pairview", C.pair_view(s, a, b, pos))

    def _current(self) -> tuple[int, dict | None]:
        t = self.query_one("#qtable", DataTable)
        i = t.cursor_row
        return i, (self.items[i] if 0 <= i < len(self.items) else None)

    def action_answer(self, what: str) -> None:
        i, s = self._current()
        if s:
            self.decide(s, what == "same", i)

    @bg(group="decide")
    def decide(self, s: dict, same: bool, row: int) -> None:
        self.call_from_thread(self.say, f"{'joining' if same else 'keeping apart'} {s.get('a_name')} and {s.get('b_name')}…")
        try:
            res = self.lt.decide(s["a"], s["b"], same=same, by=self.by, why="lattice console")
        except Exception as e:
            self.call_from_thread(self.say, f"not recorded: {e}", C.BAD)
            return
        self.undo_stack.append({"decision": res["id"], "pair": s})
        word = f"joined, now {res.get('entity')}" if same else "kept apart"
        tail = " e on the Things tab picks a value where they disagree." if same else ""
        self.call_from_thread(self.say, f"decision {res['id']}: {s.get('a_name')} and {s.get('b_name')} {word}. u undoes it.{tail}",
                              C.GOOD if same else ACCENT)
        if same and res.get("entity"):
            self.call_from_thread(self._joined, res["entity"])
        self.call_from_thread(self.load_queue, row)
        self.call_from_thread(self.load_history)

    def _joined(self, eid: str) -> None:
        """the Things tab goes to the joined thing, where e picks its values; so do the keys when no pair is left"""
        self._picked("#qtable", eid)              # until the queue fills again, with the next pair or none
        self.load_entities(eid)

    def action_skip(self) -> None:
        i, s = self._current()
        if s:
            self.skipped.add(s["key"])
            self.say(f"skipped {s.get('a_name')} and {s.get('b_name')} for this session")
            self.load_queue(i)

    @bg(group="decide")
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
        self.call_from_thread(self.load_entities, self.picks.get("#ents"))
        self.call_from_thread(self.load_history)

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
        self.push_screen(Ask("Filter the queue", "kind=tag source=ner band=high id=description min=0.8 sort=impact", now), done)

    def action_order(self) -> None:
        self.sort = SORTS[(SORTS.index(self.sort) + 1) % len(SORTS)]
        self.say(f"order: {self.sort}")
        self.load_queue(0)

    # ------------------------------------------------------------------ entities
    @bg(exclusive=True, group="ents")
    def load_entities(self, keep: str | None = None) -> None:
        """fill the Things tab, on the thing to ``keep``: it is listed first when the search or the limit leaves it out"""
        was = self.picks.get("#ents")
        res: dict[str, Any]
        extra: dict | None = None
        try:
            if self.conflicts_only:
                es = [e for e in self.lt.entities(kind=self.search.get("kind"), source=self.search.get("source"),
                                                  q=self.search.get("q"), limit=100000)["entities"]
                      if e.get("records", 0) > 1 and e.get("conflicts")]
                es.sort(key=lambda e: (-len(e.get("conflicts") or []), -len(e.get("sources") or []), e.get("name") or ""))
                res = {"entities": es[:500], "total": len(es)}
            else:
                res = self.lt.entities(kind=self.search.get("kind"), source=self.search.get("source"),
                                       q=self.search.get("q"), limit=500)
            if keep and keep not in {e["id"] for e in res["entities"]}:
                try:
                    extra = self.lt.entity(keep)
                    keep = extra["id"]            # another one, when it was joined into that
                except LatticeError:              # it is gone: the list starts at the top
                    keep = None
        except Exception as e:
            self.post_error(self._list_read, "entities", str(e))
            return
        self.post(self._list_read, "entities")
        self.post(self._show_entities, res, keep, was, extra)

    def _show_entities(self, res: dict, keep: str | None, was: str | None, extra: dict | None) -> None:
        self.ents = res["entities"]
        now = self.picks.get("#ents")
        if keep and now != was and now in {e["id"] for e in self.ents}:
            keep = now                            # highlighted while this was read: it stays
        elif extra and keep not in {e["id"] for e in self.ents}:
            self.ents = [extra, *self.ents]
        self.found = res.get("total", len(self.ents))
        self._entity_head()
        t = self.query_one("#ents", DataTable)
        self._entity_rows()
        if not self.ents:
            self._picked("#ents", None)
            self.clear_pane("#entview", Text("Nothing matches. / and an empty line clears the search.", style=C.DIM))
            return
        ids = [e["id"] for e in self.ents]
        t.move_cursor(row=ids.index(keep) if keep in ids else 0)
        self._picked("#ents", self.ents[t.cursor_row]["id"])
        self.show_entity(self.ents[t.cursor_row]["id"], "#entview")

    def _entity_head(self) -> None:
        """what the list holds, and how many are marked"""
        what = "Joins whose sources disagree" if self.conflicts_only else "Things"
        filt = " ".join(f"{k}={v}" if k != "q" else v for k, v in self.search.items())
        self.query_one("#ehead", Static).update(Text.assemble(
            (what, f"bold {C.INK}"), (f"   {self.found}", ACCENT),
            (f"   {filt}" if filt else "", C.DIM), (f"   {len(self.marks)} marked" if self.marks else "", C.WARN),
            (f"   showing {len(self.ents)}" if len(self.ents) < self.found else "", C.DIM),
            ("   / search  c " + ("all things" if self.conflicts_only else "only disagreements"), C.DIM)))

    def _entity_rows(self) -> None:
        rows = []
        for e in self.ents:
            rows.append((e["id"], [
                Text(e["id"], style=ACCENT), Text(e.get("kind") or "—", style=C.DIM),
                Text.assemble(("● " if e["id"] in self.marks else "", C.WARN), (C._fit(e.get("name") or e["id"], 24 if self.narrow else 36), C.INK)),
                Text(C._fit(", ".join(e.get("sources") or []), 30), style=C.DIM), str(e.get("records", "")),
                Text(C._fit(", ".join(e.get("conflicts") or []), 30), style=C.WARN)]))
        self._fill("ents", rows)

    @on(DataTable.RowHighlighted, "#ents")
    def _ent_highlight(self, ev: DataTable.RowHighlighted) -> None:
        if 0 <= ev.cursor_row < len(self.ents):
            eid = self.ents[ev.cursor_row]["id"]
            self._picked("#ents", eid)
            self.show_entity(eid, "#entview")

    def action_search(self) -> None:
        now = " ".join(f"{k}={v}" if k != "q" else v for k, v in self.search.items())

        def done(text: str | None) -> None:
            if text is None:
                return
            try:
                self.search = parse_search(text)
            except ValueError as e:
                self.say(str(e), C.BAD)
                return
            self.load_entities()
        self.push_screen(Ask("Search entities", "words in the name, kind=equipment source=erp", now), done)

    def action_conflicts(self) -> None:
        self.conflicts_only = not self.conflicts_only
        self.say("joined entities whose sources disagree, most disagreements first" if self.conflicts_only else "every entity")
        self.load_entities()

    def action_edit(self) -> None:
        """change the marked things together, or the selected one on its own screen"""
        if self.marks and self.shown() == "#ents":
            self.up.start(self.up.many(list(self.marks.values())))
        elif self.selected:
            self.up.open(self.selected)
        else:
            self.say("select a thing first", C.WARN)

    def action_undo_edit(self) -> None:
        self.up.start(self.up.undo())

    def action_new_thing(self) -> None:
        self.up.start(self.up.new_thing())

    def action_retired(self) -> None:
        self.up.start(self.up.retired())

    def action_mark(self) -> None:
        """mark the highlighted thing, or not any more, and go to the next"""
        t = self.query_one("#ents", DataTable)
        i = t.cursor_row
        if 0 <= i < len(self.ents):
            e = self.ents[i]
            if self.marks.pop(e["id"], None) is None:
                self.marks[e["id"]] = e
            self._marked(i + 1)

    def unmark(self, ids: Iterable[str] | None = None) -> None:
        """clear the marks on these things, or every one"""
        for eid in list(self.marks if ids is None else ids):
            self.marks.pop(eid, None)
        self._marked(self.query_one("#ents", DataTable).cursor_row)

    def _marked(self, row: int) -> None:
        self._entity_rows()
        self.query_one("#ents", DataTable).move_cursor(row=min(row, max(0, len(self.ents) - 1)))
        self._entity_head()
        self._choices()                           # e says how many it changes

    def action_mark_all(self) -> None:
        """mark everything the search finds, on screen or not; when it all is, nothing"""
        self.up.start(self._mark_all())

    async def _mark_all(self) -> None:
        got: dict[str, Any] = {"entities": self.ents, "total": len(self.ents)} if self.conflicts_only else await self.up.call(
            self.lt.entities, kind=self.search.get("kind"), source=self.search.get("source"), q=self.search.get("q"), limit=MARKS_MAX)
        found = got["entities"]
        if not found:
            self.say("nothing here to mark", C.WARN)
        elif all(e["id"] in self.marks for e in found):
            self.unmark(e["id"] for e in found)
        elif len(new := {e["id"]: e for e in found} | self.marks) > MARKS_MAX or got["total"] > MARKS_MAX:
            self.say(f"{max(len(new), got['total']):,} is more than the {MARKS_MAX:,} that can be marked at once: narrow the search with /", C.WARN)
        else:
            self.marks.update(new)
            self._marked(self.query_one("#ents", DataTable).cursor_row)

    def _changed(self, eid: str) -> None:
        """a thing's values or records changed: the panes that show it read it again"""
        self.load_entities(eid)                   # and its own pane
        for tab, pane in PANES.items():
            if tab != "#ents" and self.picks.get(tab) == eid:
                self.show_entity(eid, pane)

    def action_split(self) -> None:
        eid = self.selected
        if not eid:
            self.say("select a thing first", C.WARN)
            return

        # a number is the record beside it on screen: when the list changes behind the dialog, nobody can say which one
        pane = PANES.get(self.shown(), "")
        on, numbered = seen = self.records.get(pane, ("", []))

        def done(ref: str | None) -> None:
            if ref and ref.isdecimal():
                if self.records.get(pane, ("", [])) != seen:
                    self.say(f"not split: the records of {eid} changed meanwhile. Look again, then press x", C.WARN)
                    return
                if on != eid:
                    self.say(f"no numbered records of {eid} on this tab: give the record as source:key", C.WARN)
                    return
                if not 1 <= int(ref) <= len(numbered):
                    self.say(f"not split: {eid} has no record number {ref}", C.WARN)
                    return
                ref = numbered[int(ref) - 1]
            if ref:
                self.split(eid, ref)
        self.push_screen(Ask(f"Split a record off {eid}: it becomes its own thing, kept apart from the rest for good",
                             "the record's number in the Records list, or source:key"), done)

    @bg(group="decide")
    def split(self, eid: str, ref: str) -> None:
        try:
            res = split_off(self.lt, self.lt.entity(eid), ref, self.by, "lattice console: split")
        except Exception as e:
            self.call_from_thread(self.say, f"not split: {e}", C.BAD)
            return
        self.call_from_thread(self.say, f"decision {res['id']}: {res['record']} split off {eid}" +
                              (f", now {res['entity']}" if res.get("entity") else "") + "." +
                              (f" Only it held the rest together: they are now {len(res['rest'])} things."
                               if len(res["rest"]) > 1 else "") + " z on the History tab undoes it.", C.WARN)
        self.call_from_thread(self._changed, eid)
        self.call_from_thread(self.load_history)

    def action_pair(self, what: str) -> None:
        eid = self.selected
        if not eid:
            self.say("select a thing first", C.WARN)
            return
        same = what == "same"

        def done(ref: str | None) -> None:
            if ref:
                self.decide_with(eid, ref, same)
        q = (f"Join {eid} with another thing: they are one" if same else
             f"Keep {eid} apart from another thing, for good (a refused join between different things, say)")
        self.push_screen(Ask(q, "an entity id, source:key, or scheme=value"), done)

    @bg(group="decide")
    def decide_with(self, eid: str, ref: str, same: bool) -> None:
        try:
            res = self.lt.decide(eid, ref, same=same, by=self.by, why="lattice console")
        except Exception as e:
            self.call_from_thread(self.say, f"not recorded: {e}", C.BAD)
            return
        word = f"joined, now {res.get('entity')}" if same else "kept apart"
        self.call_from_thread(self.say, f"decision {res['id']}: {eid} and {ref} {word}. z on the History tab undoes it.",
                              C.GOOD if same else ACCENT)
        if same and res.get("entity") and self.picks.get("#ents") == eid:
            self.call_from_thread(self._picked, "#ents", res["entity"])         # its id can be the other one's now
        self.call_from_thread(self.action_refresh)

    # ------------------------------------------------------------------ the tree
    @bg(exclusive=True, group="tree")
    def load_hierarchies(self) -> None:
        try:
            self.hiers = self.lt.hierarchies()
        except Exception as e:
            self.post_error(self._list_read, "hierarchies", str(e))
            return
        self.post(self._list_read, "hierarchies")
        if self.hiers and self.hier not in {h["name"] for h in self.hiers}:
            self.hier = self.hiers[0]["name"]
        self.post(self._tree_roots)

    def _tree_roots(self) -> None:
        tree = self.query_one("#htree", Tree)
        tree.clear()
        self._picked("#htree", None)              # and the line of choices has the hierarchies
        if self.mapping and self.hiers:
            self.load_map(self.query_one(MapView).chosen)
        elif self.mapping:
            self.set_mapping(False)               # nothing to draw: the list says why
        if not self.hiers:
            self.clear_pane("#treeside", Text("No hierarchies: declare one in the ontology (hierarchies:, or hierarchy: true on a relation "
                           "type) to browse it here.", style=C.DIM))
            return
        h = next(x for x in self.hiers if x["name"] == self.hier)
        tree.root.set_label(Text(h["label"]))
        self.clear_pane("#treeside", Group(C.hierarchies_view(self.hiers), Text(""),
                                           Text("→ opens a level, ← closes it.", style=C.DIM)))
        self.fill(tree.root, None)

    def action_next_hierarchy(self) -> None:
        if self.hiers:
            names = [h["name"] for h in self.hiers]
            self.action_hierarchy(names[(names.index(self.hier) + 1) % len(names)])

    def action_hierarchy(self, name: str) -> None:
        if name != self.hier:
            self.hier = name
            self._tree_roots()

    def action_map(self) -> None:
        """the hierarchy as a map, from the thing highlighted in the list, and back"""
        if not self.hiers and not self.mapping:
            self.say("no hierarchy to draw: the ontology declares none", C.WARN)
            return
        self.set_mapping(not self.mapping)
        if self.mapping:
            self.load_map(self.picks.get("#htree"))

    def set_mapping(self, on: bool) -> None:
        """show the map or the list, and keep the focus when it was on the other"""
        had = self.focused in (self.query_one("#htree"), self.query_one("#map"), self.query_one("#tree-scroll"))
        self.mapping = on
        self.query_one("#listing").display = not on
        self.query_one("#mapping").display = on
        self._own_pick()
        if had:
            self.query_one(self.main_of("tree")).focus()

    def action_next_top(self) -> None:
        top = self.query_one(MapView).top
        if top and len(self.tops) > 1:
            i = self.tops.index(top["id"]) if top["id"] in self.tops else -1
            self.load_map(self.tops[(i + 1) % len(self.tops)])
        else:
            self.say("this hierarchy has only one top")

    def map_picked(self, eid: str) -> None:
        """a thing was selected on the map"""
        m = self.query_one(MapView)
        self._picked("#map", eid)
        self._map_words()
        n = D.index(m.top)[eid] if m.top else {}
        if n.get("children_total") and not n.get("children"):
            self.load_map(eid)

    def load_map(self, eid: str | None) -> None:
        """the hierarchy around a thing: from the top it sits under, as far down as a map can use"""
        self._read_map(eid, self.query_one(MapView).chosen)

    @bg(exclusive=True, group="map")
    def _read_map(self, eid: str | None, was: str | None) -> None:
        hier = self.hier
        try:
            tops = self.lt.tree(None, hierarchy=hier, depth=0)["roots"]
            way = [{"id": tops[0]["id"]}] if tops else []
            if eid:
                paths = self.lt.path(eid, hierarchy=hier)["paths"]
                if len(paths[0]) > 1 or eid in {t["id"] for t in tops}:
                    # one that comes back on itself starts with the thing it met again: the rest of it is the way
                    straight = [p for p in paths if not any(n.get("cycle") for n in p)]
                    way = min(straight or [[n for n in p if not n.get("cycle")] for p in paths], key=len)
            if not way:
                self.post(self._show_map, hier, None, None, was, {}, [])
                return
            chosen = way[-1]["id"]
            res = self.lt.tree(way[0]["id"], hierarchy=hier, depth=12, limit=MAP_CHILDREN, nodes=MAP_THINGS)
            top = res["roots"][0]
            here = D.index(top).get(chosen) or {}
            if not here or (here.get("children_total") and not here.get("children")):
                # too far down a big tree to be in it: the thing and what is under it, on the way it sits at
                top = self.lt.tree(chosen, hierarchy=hier, depth=12, limit=MAP_CHILDREN, nodes=MAP_THINGS)["roots"][0]
                top = D.hang([self.lt.tree(n["id"], hierarchy=hier, depth=1, limit=MAP_CHILDREN)["roots"][0]
                              for n in way[:-1]], top)
        except Exception as e:
            self.call_from_thread(self.say, f"map: {e}", C.BAD)
            return
        self.post(self._show_map, hier, top, chosen, was, res.get("kind_info") or {}, [t["id"] for t in tops])

    def _show_map(self, hier: str | None, top: dict | None, chosen: str | None, was: str | None, info: dict,
                  tops: list[str]) -> None:
        if hier != self.hier:                     # h was pressed meanwhile: that one's map is on its way
            return
        self.tops = tops
        m = self.query_one(MapView)
        if top and m.chosen != was and m.chosen in D.index(top):
            chosen = m.chosen                     # picked while this was read: it stays picked
        m.show(top, chosen, info)
        self._picked("#map", chosen)
        self._map_words()

    def _map_words(self) -> None:
        """the line above the map and the ones below it"""
        m = self.query_one(MapView)
        h = next((x for x in self.hiers if x["name"] == self.hier), {})
        head = Text.assemble((h.get("label") or "", f"bold {C.INK}"))
        if m.top is None or m.chosen is None:
            self.query_one("#map-head", Static).update(head)
            self.query_one("#map-caption", Static).update(
                Text("Nothing in this hierarchy yet: no relations of its types link two things.", style=C.DIM))
            return
        head.append(f"   {D.label(m.top)}", style=C.DIM)
        if len(self.tops) > 1 and m.top["id"] in self.tops:
            head.append(f"   {self.tops.index(m.top['id']) + 1} of {len(self.tops)}, ", style=C.DIM)
            head.append("t for the next", style=Style(meta={"@click": "app.next_top"}))
        self.query_one("#map-head", Static).update(head)
        self.query_one("#map-caption", Static).update(D.map_caption(m.top, m.chosen, h.get("outside")))

    @bg(group="tree-fill")
    def fill(self, node, eid: str | None) -> None:
        try:
            res = self.lt.tree(eid, hierarchy=self.hier, depth=1, limit=500)
        except Exception as e:
            self.call_from_thread(self.say, f"tree: {e}", C.BAD)
            return
        kids = res["roots"] if eid is None else (res["roots"][0].get("children") or [])
        more = 0 if eid is None else res["roots"][0].get("more", 0)
        self.post(self._add_kids, node, kids, more, res.get("kind_info") or {})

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
            self.query_one("#htree", Tree).move_cursor(node.children[0])
            self._picked("#htree", kids[0]["id"])

    @on(Tree.NodeExpanded, "#htree")
    def _tree_open(self, ev: Tree.NodeExpanded) -> None:
        d = ev.node.data or {}
        if d.get("id") and not d.get("loaded"):
            ev.node.add_leaf(Text("…", style=C.DIM))
            self.fill(ev.node, d["id"])

    @on(Tree.NodeHighlighted, "#htree")
    def _tree_pick(self, ev: Tree.NodeHighlighted) -> None:
        d = ev.node.data or {}
        if d.get("id"):
            self._picked("#htree", d["id"])
            self.show_entity(d["id"], "#treeside")

    def show_entity(self, eid: str, where: str) -> None:
        """a thing's details in a pane. A new read replaces only that pane's last one: the tabs fill at the same time"""
        self.run_worker(functools.partial(self._read_entity, eid, where, self.lt.ns), thread=True, exclusive=True, group=where)

    def clear_pane(self, where: str, view: Any) -> None:
        """a pane with no thing in it: details still on their way must not land over it"""
        self.workers.cancel_group(self, where)
        self._show_pane(where, view)

    def _show_pane(self, where: str, view: Any, eid: str = "", records: list[str] | None = None) -> None:
        self.records[where] = (eid, records or [])
        self.query_one(where, Panel).show(view)

    def _read_entity(self, eid: str, where: str, ns: str) -> None:
        get_current_worker()._lattice_ns = ns     # type: ignore[attr-defined]  # what post checks, as in bg
        try:
            e = self.lt.entity(eid)
            paths = []
            for h in self.hiers:
                p = self.lt.path(eid, hierarchy=h["name"])
                if any(len(x) > 1 for x in p["paths"]):
                    paths.append((h["label"], p))
        except Exception as ex:
            if getattr(ex, "status", 0) != 404:       # one that was retired meanwhile: the pane says so
                self.call_from_thread(self.say, f"{ex}", C.WARN)
            self.post(self._show_pane, where, Text(f"{eid}: couldn't read it. {ex}", style=C.WARN))
            return
        parts: list = []
        for label, p in paths:
            for x in p["paths"]:
                parts.append(Text.assemble((f"{label}  ", C.DIM), C.breadcrumb(x, p.get("kind_info"))))
        if parts:
            parts.append(Text(""))
        if where == "#entview" and len(e.get("members") or []) > 1 and not self.narrow:
            parts.append(C.join_view(e))      # side by side; the view below says the same in less width
        parts.append(C.entity_view(e))
        self.post(self._show_pane, where, Group(*parts), eid, [m["ref"] for m in e.get("members") or []])

    # ------------------------------------------------------------------ neighbors
    def action_neighbors(self) -> None:
        if not self.selected:
            self.say("pick a thing first: on Things or Tree, or with g", C.WARN)
            return
        self.load_neighbors(self.selected)
        self.open_neighbors()

    def open_neighbors(self) -> None:
        """a thing's neighbors in place of the Things tab's list, until esc"""
        now = self.query_one("#tabs", TabbedContent).active
        if not (self.connected and now == "things"):
            self.came_from = now
        self.set_connected(True)
        self.open_tab("things")
        if self.drawn:                            # it may have been hidden while the window changed size
            self.query_one(AroundView).draw()

    def action_leave_neighbors(self) -> None:
        """from a thing's neighbors to where they were opened"""
        self.set_connected(False)
        self.open_tab(self.came_from)

    def set_connected(self, on: bool, focus: bool = False) -> None:
        """show a thing's neighbors or the list of things; ``focus``: keep the focus when it was on the other"""
        had = focus and self.focused is not None and self.query_one("#things") in self.focused.ancestors
        self.connected = on
        self.query_one("#ent-listing").display = not on
        self.query_one("#nbr-listing").display = on and not self.drawn
        self.query_one("#drawn").display = on and self.drawn
        self._own_pick()
        if had:
            self.query_one(self.main_of("things")).focus()

    def action_goto(self) -> None:
        def done(ref: str | None) -> None:
            if ref:
                self.find(ref)
        self.push_screen(Ask("Go to a thing", "an entity id, source:key, or scheme=value"), done)

    @bg(group="find")
    def find(self, ref: str) -> None:
        try:
            hits = self.lt.lookup_all(ref) if not ref.startswith("lt-") else [self.lt.entity(ref)["id"]]
        except Exception as e:
            self.call_from_thread(self.say, f"{ref}: {e}", C.BAD)
            return
        if len(hits) != 1:
            self.call_from_thread(self.say, f"{ref} names {'no entity' if not hits else f'{len(hits)} entities'}", C.WARN)
            return
        self.call_from_thread(self.load_neighbors, hits[0])
        self.call_from_thread(self.open_neighbors)

    @bg(exclusive=True, group="nbrs")
    def load_neighbors(self, eid: str, again: bool = False) -> None:
        """show a thing and its neighbors; ``again`` is a refresh, which keeps what is picked on the drawing"""
        try:
            res = self.lt.neighbors(eid, depth=1)
        except Exception as e:
            self.call_from_thread(self.say, f"neighbors: {e}", C.BAD)
            return
        self.focus_id = res["root"]
        self.post(self._nbrs_root, res)
        self.post(self._show_around, res, again)

    def action_around(self) -> None:
        """the thing and what it connects to as a drawing, and back"""
        self.set_drawn(not self.drawn)
        if self.drawn:
            self.query_one(AroundView).draw()

    def set_drawn(self, on: bool) -> None:
        """show the drawing or the list, and keep the focus when it was on the other"""
        self.drawn = on
        self.set_connected(self.connected, focus=True)

    def _show_around(self, res: dict, again: bool = False) -> None:
        a = self.query_one(AroundView)
        keep = a.chosen if again and a.res and a.res["root"] == res["root"] else None
        a.show(res)
        if keep and a.drawing and a.drawing.spot(keep):       # still drawn: it can be gone, or among "… N more" now
            a.chosen = keep
            a.draw()
        self._picked("#around", a.chosen)
        self._around_words()

    def around_picked(self, eid: str) -> None:
        """a thing was selected on the drawing"""
        self._picked("#around", eid)
        self._around_words()

    def _around_words(self) -> None:
        """the line below the drawing: what the selected thing is"""
        a = self.query_one(AroundView)
        n = next((e for e in (a.res or {}).get("entities") or [] if e["id"] == a.chosen), None)
        line = C.node_label(n, a.info) if n else Text("")
        if a.res and a.chosen != a.res["root"]:
            line.append("   enter goes on to it", style=C.DIM)
        elif a.res and not a.res.get("relations"):
            line.append("   connects to nothing", style=C.DIM)
        self.query_one("#around-caption", Static).update(line)

    def _nbrs_root(self, res: dict) -> None:
        tree = self.query_one("#nbrs", Tree)
        if not tree.root.children:                # the hint goes now: the details can be late, or never come
            self.query_one("#nbrside", Panel).show(Text(""))
        tree.clear()
        info = res.get("kind_info") or {}
        root = next((x for x in res["entities"] if x["id"] == res["root"]), {"id": res["root"]})
        top = tree.root.add(C.node_label(root, info, show_id=False), data={"id": root["id"], "loaded": True}, expand=True)
        self._add_hops(top, res, root["id"], set())
        tree.move_cursor(top)
        self._picked("#nbrs", root["id"])
        self.show_entity(root["id"], "#nbrside")

    def _add_hops(self, node, res: dict, eid: str, skip: set) -> None:
        info = res.get("kind_info") or {}
        ents = {x["id"]: x for x in res["entities"]}
        groups: dict = {}
        for r in res.get("relations") or []:
            if r["from_entity"] == eid and r["to_entity"] not in skip:
                groups.setdefault(("out", r["type"]), []).append((r["to_entity"], r))
            elif r["to_entity"] == eid and r["from_entity"] not in skip:
                groups.setdefault(("in", r["type"]), []).append((r["from_entity"], r))
        for (d, typ), rels in sorted(groups.items(), key=lambda kv: (kv[0][0] != "out", kv[0][1])):
            items = C.by_thing(rels)
            g = node.add(Text.assemble(("→ " if d == "out" else "← ", ACCENT), (typ, f"bold {C.INK}"), (f"  {len(items)}", C.DIM)),
                         expand=len(groups) <= 6)
            for other, when in sorted(items, key=lambda x: ((ents.get(x[0]) or {}).get("kind") or "", (ents.get(x[0]) or {}).get("name") or "")):
                lab = C.node_label(ents.get(other) or {"id": other}, info, show_id=False)
                if when:
                    lab.append(f"  {when}", style=C.DIM)
                g.add(lab, data={"id": other, "loaded": False, "from": eid})

    @on(Tree.NodeExpanded, "#nbrs")
    def _nbr_open(self, ev: Tree.NodeExpanded) -> None:
        d = ev.node.data or {}
        if d.get("id") and not d.get("loaded"):
            d["loaded"] = True
            self.hop(ev.node, d["id"], d.get("from"))

    @bg(group="hop")
    def hop(self, node, eid: str, came_from: str | None) -> None:
        try:
            res = self.lt.neighbors(eid, depth=1)
        except Exception as e:
            self.call_from_thread(self.say, f"neighbors: {e}", C.BAD)
            return
        self.post(self._add_hops, node, res, eid, {came_from} if came_from else set())

    @on(Tree.NodeHighlighted, "#nbrs")
    def _nbr_pick(self, ev: Tree.NodeHighlighted) -> None:
        d = ev.node.data or {}
        if d.get("id"):
            self._picked("#nbrs", d["id"])
            self.show_entity(d["id"], "#nbrside")

    # ------------------------------------------------------------------ the ontology
    @bg(exclusive=True, group="onto")
    def load_ontology(self) -> None:
        try:
            rep = self.lt.ontology_report()
            model = self.lt.scoring()
        except Exception as e:
            self.post_error(self._list_read, "ontology", str(e))
            return
        self.post(self._list_read, "ontology")
        ns = self.lt.ns
        view = Group(C.ontology_view(rep["ontology"], rep, ns), Text(""), C.schema_tree(rep["ontology"], rep, ns),
                     Text(""), C.scoring_view(model, ns))
        self.post(self.show_in, "#onto", view)
        self.post(self._show_links, C.connections(rep["ontology"], rep), rep["ontology"].get("kinds") or {})

    def _show_links(self, con: dict, info: dict) -> None:
        """what connects to what: a grid, or on a phone a list"""
        t = self.query_one("#links", DataTable)
        if (con, info) != self.con:               # else it stays where it was scrolled to
            self.con = (con, info)
            t.clear(columns=True)
            name = lambda k: C.swatch(k, info) + Text(k or "(no kind)", style=f"bold {C.INK}")
            t.add_columns(Text("from ↓   to →", style=C.DIM), *(name(k) for k in con["cols"]))
            for k, n in con["rows"]:
                cells = [con["cells"].get((k, to)) or [] for to in con["cols"]]
                t.add_row(name(k) + Text(f"  {n:,}", style=C.DIM),
                          *(Text("\n").join(C.link_count(*x) for x in c) if c else Text("·", style=LINE) for c in cells),
                          height=max([1, *map(len, cells)]))
            self.query_one("#links-list", Panel).show(C.connections_list(con, info))
        self.query_one("#links-words", Static).update(C.connections_words(con))

    # ------------------------------------------------------------------ issues
    @bg(exclusive=True, group="issues")
    def load_issues(self) -> None:
        try:
            issues = [i for i in self.lt.issues() if i.get("type") != "hierarchy"]
            hs = self.lt.hierarchies()
            checks = [self.lt.hierarchy_check(h["name"], limit=100) for h in hs if h.get("problems")]
        except Exception as e:
            self.post_error(self._list_read, "issues", str(e))
            return
        self.post(self._list_read, "issues")
        parts: list = [Text.assemble(("Issues", f"bold {C.INK}"), ("   i shows the suggestions", C.DIM)), C.issues_table(issues)]
        if hs:
            parts += [Text(""), C.hierarchies_view(hs)]
        for c in checks:
            parts += [Text(""), C.hierarchy_check_view(c)]
        self.post(self._issues_read, Group(*parts), len(issues) + sum(h.get("problems") or 0 for h in hs))

    def _issues_read(self, view: Group, count: int) -> None:
        self.query_one("#issues-panel", Panel).show(view)
        self.issue_count = count
        self._queue_head()

    @on(events.Click, "#qhead")
    def _head_tapped(self) -> None:               # a phone has no i without its keyboard
        if self.issue_count:
            self.action_issues()

    def action_issues(self) -> None:
        """the Review tab's issues, and its suggestions again"""
        self._show_issues(not self.issuing)
        self.open_tab("review")

    def _show_issues(self, on: bool) -> None:
        self.issuing = on
        self.query_one("#pairs").display = not on
        self.query_one("#issues-scroll").display = on

    # ------------------------------------------------------------------ history
    @bg(exclusive=True, group="history")
    def load_history(self) -> None:
        try:
            ds = history_rows(self.lt.decisions(), self.lt.edits(limit=1000)["edits"])
            evs = self._latest_events(200)
        except Exception as e:
            self.post_error(self._list_read, "history", str(e))
            return
        self.post(self._list_read, "history")
        self.post(self._show_history, ds, evs)

    def _show_history(self, ds: list[dict], evs: list[dict]) -> None:
        t = self.query_one("#decs", DataTable)
        keep = t.cursor_row
        if ds != self.decs or not ds:             # else it is as it was, and so is where it was scrolled to
            held = _row_id(self.decs[keep]) if 0 <= keep < len(self.decs) else None
            self.decs = ds
            self._decision_rows()
            self.refresh_bindings()
            self._choices()                       # z is there once there is one
            ids = [_row_id(d) for d in ds]
            if ds:                                # on the same decision wherever it is now, since z takes that one back
                t.move_cursor(row=ids.index(held) if held in ids else min(keep, len(ds) - 1))
        parts: list = [Text.assemble(("Decisions and edits", f"bold {C.INK}"), (f"   {len(ds)}", ACCENT),
                                     ("   newest first above; z takes the highlighted one back", C.DIM))]
        if not ds:
            parts.append(Text("Nothing yet: answer pairs on the Review tab, or press e on a thing to change it.", style=C.DIM))
        parts += [Text(""), Text.assemble(("Latest events", f"bold {C.INK}"), ("   newest last; `lattice events -f` follows them", C.DIM))]
        parts += [C.event_line(ev) for ev in evs] or [Text("No events yet.", style=C.DIM)]
        self.query_one("#events-panel", Panel).show(Group(*parts))

    def _decision_rows(self) -> None:
        rows = []
        for d in self.decs:
            fit = 14 if self.narrow else 34
            if "changes" in d:
                gone, first, n = d["undone"], d["changes"][0], len(d["changes"])
                rows.append((_row_id(d), [
                    Text(f"e{d['id']}", style=C.DIM), Text("taken back" if gone else "edit", style=C.DIM if gone else ACCENT),
                    Text(C._fit(change_words(first), 30 if self.narrow else 60), style=C.DIM if gone else C.INK),
                    Text(f"and {n - 1} more" if n > 1 else "", style=C.DIM), Text(d["by"]),
                    Text(C._fit(d["why"], 30), style=C.DIM), Text(C._when(d["at"]), style=C.DIM)]))
                continue
            word, style, other = C.decision_words(d)
            rows.append((_row_id(d), [
                Text(str(d["id"]), style=C.DIM), Text(word, style=style),
                Text(C._fit(d["a"], fit), style=C.INK), Text(C._fit(other, fit), style=C.INK), Text(d.get("by") or ""),
                Text(C._fit(d.get("why") or "", 30), style=C.DIM), Text(C._when(d.get("at")), style=C.DIM)]))
        self._fill("decs", rows)

    def action_undecide(self) -> None:
        t = self.query_one("#decs", DataTable)
        i = t.cursor_row
        if not 0 <= i < len(self.decs):
            return
        d = self.decs[i]
        if "changes" in d:
            self.up.start(self._take_back(d))
            return
        what = (f"{d['a']} was split off {C.decision_words(d)[2]}. All of it is taken back" if d.get("rest") else
                f"{d['a']} and {d['b']} are {'one thing' if d['same'] else 'different things'}")

        def done(yes: bool | None) -> None:
            if yes:
                self.undecide(d)
        self.push_screen(ConfirmScreen(f"Take back decision {d['id']}?\n\n{what}"
                                       f" ({d.get('by') or 'someone'}, {C._when(d.get('at'))})."), done)

    async def _take_back(self, e: dict) -> None:
        """an edit's undo, after a look at what it did"""
        if e["undone"]:
            self.say(f"edit {e['id']} was taken back already, by {e['undone_by'] or 'someone'}", C.WARN)
            return
        if await self.push_screen_wait(ConfirmScreen(f"Take back edit {e['id']}?", undo_view(e))):
            await self.up.call(self.lt.undo_edit, e["id"], by=self.by)
            self.up.offer([m for m in self.up.made if m != e["id"]])
            self.say(f"edit {e['id']} taken back", C.WARN)
            self.action_refresh()

    @bg(group="decide")
    def undecide(self, d: dict) -> None:
        try:
            res = self.lt.undecide(d["id"])
        except Exception as e:
            self.call_from_thread(self.say, f"couldn't undo decision {d['id']}: {e}", C.BAD)
            return
        extra = (f" It was an automatic join, so the pair is now recorded as different (decision {res['replaced_by']})."
                 if res.get("replaced_by") else "")
        self.call_from_thread(self.say, f"decision {d['id']} taken back.{extra}", C.WARN)
        self.call_from_thread(self.action_refresh)


def _row_id(d: dict) -> str:
    """a row of the History tab: an edit's number and a decision's can be the same"""
    return f"e{d['id']}" if "changes" in d else str(d["id"])


def history_rows(decisions: list[dict], edits: list[dict]) -> list[dict]:
    """what people decided and what they changed by hand, newest first"""
    return sorted([*C.split_rows(decisions), *(e for e in edits if e["changes"])], key=lambda d: (d.get("at") or 0, d["id"]), reverse=True)


def _user() -> str:
    try:
        return getpass.getuser()
    except Exception:  # no user name in this environment
        return "console"


def run_tui(lt, by: str = "", refresh: float = 30.0, splash: bool = True, namespaces: list[str] | None = None,
            tab: str = "home") -> int:
    app = LatticeTUI(lt, by=by, refresh=refresh, splash=splash, namespaces=namespaces, tab=tab)
    app.run()
    return app.return_code or 0                 # 1 when it fell over
