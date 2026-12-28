"""The console's screens for keeping things right by hand: a thing's values and relations, a new thing, retiring one, and the
same on many at once.

Every question is asked by one screen, :class:`Pick`: a list to choose from, which narrows as you type, and where it makes
sense takes what you typed. What an edit would do is shown by :class:`Review` before anything big changes. The questions of one
job follow each other in :class:`Upkeep`, whose methods run as workers of the app, and every change goes out as one edit
(:mod:`lattice.edits`), which ``u`` takes back.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from typing import TYPE_CHECKING, Any, ClassVar, NamedTuple

from rich.console import Group, RenderableType
from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Input, OptionList, Static
from textual.widgets.option_list import Option

from . import console as C
from .client import LatticeError
from .console import ACCENT, ACCENT_SOFT, BAD, CANVAS, DIM, GOOD, INK, LINE, PANEL, WARN
from .edit_views import edit_view, edit_words, value_text

if TYPE_CHECKING:
    from .tui import LatticeTUI

FOUND = 40                             # things a search lists
KINDS_EACH = 8                         # kinds looked up one by one; for more, what is found is sorted out here when it all fits
HAND = "hand"


class Choice(NamedTuple):
    value: Any
    label: str | Text
    note: str = ""
    names: tuple[str, ...] = ()        # what it is called, where a new name can be typed instead

    def row(self) -> Text:
        out = Text(self.label, style=INK) if isinstance(self.label, str) else self.label.copy()
        return out.append(f"  {self.note}", style=DIM) if self.note else out


Find = Callable[[str], Awaitable[list[Choice]]]


class Choices(Static):
    """The line of choices (:func:`lattice.console.choice`): a tap on a key does what the key does, as one on its words does."""

    async def on_click(self, event: events.Click) -> None:
        tap = event.style.meta.get("tap")
        if tap:
            await self.run_action(tap)


class Pick(ModalScreen[Any]):
    """Choose one of a list, or type. Gives the choice's value, or None.

    choices narrow as you type; find looks things up instead; typed makes a choice of what was typed. It is listed first, or
    with new after the choices whose name starts with it. A choice of just that name takes its place, at the top."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "dismiss(None)", "cancel")]
    DEFAULT_CSS = f"""
    Pick {{ align: center middle; background: {CANVAS} 60%; }}
    Pick > Vertical {{ width: 86; max-width: 98%; height: auto; max-height: 96%; padding: 0 1; background: {PANEL};
                       border: round {ACCENT}; }}
    Pick .title {{ padding: 0 1; margin-bottom: 1; }}
    Pick .foot {{ padding: 0 1; color: {DIM}; }}
    Pick OptionList {{ height: auto; max-height: 20; margin: 1 0; padding: 0 1; border: none; background: {PANEL}; }}
    Pick OptionList:focus {{ border: none; }}
    Pick OptionList > .option-list--option-highlighted {{ background: {ACCENT_SOFT}; color: {INK}; text-style: none; }}
    """

    def __init__(self, title: str | Text, choices: Iterable[Choice] = (), find: Find | None = None,
                 typed: Callable[[str], Choice | None] | None = None, hint: str = "", value: str = "", new: bool = False):
        super().__init__()
        self.says = Text(title, style=f"bold {INK}") if isinstance(title, str) else title
        self.choices, self.find, self.typed, self.hint, self.value, self.new = list(choices), find, typed, hint, value.strip(), new
        self.shown: list[Choice] = []
        self.looking = self.entered = False               # a search is under way, and enter was pressed during it

    @property
    def types(self) -> bool:
        return bool(self.find or self.typed or self.hint)

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.says, classes="title")
            if self.types:
                yield Input(value=self.value, placeholder=self.hint or "type to narrow the list")
            yield OptionList()
            yield Static("enter or a tap picks, esc goes back", classes="foot")

    def on_mount(self) -> None:
        self.query_one(Input if self.types else OptionList).focus()
        self._narrow(self.value)
        self._fit()

    def on_resize(self) -> None:
        self._fit()

    def _fit(self) -> None:
        """the list takes the lines that the rest leaves, so what is highlighted is always in sight"""
        ol = self.query_one(OptionList)
        ol.styles.max_height = max(3, min(20, self.size.height - 13))
        self.call_after_refresh(ol.scroll_to_highlight)

    @on(Input.Changed)
    def _typing(self, ev: Input.Changed) -> None:
        self._narrow(ev.value)

    def _narrow(self, text: str) -> None:
        text = text.strip()
        new = text if text != self.value else ""          # what it starts with is what there is now, not something typed
        own = [c for c in [self.typed(new)] if c] if self.typed and new else []
        self.entered = False
        if self.find:
            self.looking = True
            self.run_worker(self._look(text, own), exclusive=True, group="look")
            return
        words = new.lower().split()
        found = [c for c in self.choices if all(w in c.row().plain.lower() for w in words)]
        if self.new and own:
            low = new.lower()
            just = [c for c in found if low in (n.lower() for n in c.names)]
            like = [c for c in found if c not in just and any(w.startswith(low) for n in c.names for w in (n.lower(), *n.lower().split()))]
            own = just or own
            self._list((own + like if just else like + own) + [c for c in found if c not in just and c not in like])
        else:
            self._list(own + found)

    async def _look(self, text: str, own: list[Choice]) -> None:
        assert self.find
        await asyncio.sleep(0.15 if text else 0)          # not at every letter
        try:
            found = await self.find(text)
        except (LatticeError, OSError) as e:              # refused, or the server is away
            self.looking = self.entered = False
            self._list([], str(e))
            return
        self.looking = False
        self._list(own + found)
        if self.entered:
            self._enter()

    def _list(self, choices: list[Choice], trouble: str = "") -> None:
        if not self.is_attached or not self.query(OptionList):
            return
        self.shown = choices
        ol = self.query_one(OptionList)
        ol.clear_options()
        ol.add_options([Option(c.row()) for c in choices] or [
            Option(Text(trouble or ("nothing matches" if not self.typed or self.choices else "type it above"), style=WARN if trouble else DIM), disabled=True)])
        # with nothing typed over the value there is now, or only cleared, nothing is picked yet: enter must not take the first
        ol.highlighted = 0 if choices and not (self.value and self.query_one(Input).value.strip() in ("", self.value)) else None

    def on_key(self, event: Any) -> None:
        """the arrows move in the list while the typing goes on"""
        if event.key in ("up", "down") and isinstance(self.focused, Input):
            event.stop()
            ol = self.query_one(OptionList)
            (ol.action_cursor_up if event.key == "up" else ol.action_cursor_down)()

    @on(Input.Submitted)
    def _enter(self) -> None:
        """takes the highlighted choice: never one of a list that what was just typed is about to replace"""
        if self.looking:
            self.entered = bool(self.query_one(Input).value.strip())      # not one that was meant for the list before
            return
        i = self.query_one(OptionList).highlighted
        if i is not None and i < len(self.shown):
            self.dismiss(self.shown[i].value)
        elif self.query_one(Input).value.strip() == self.value:
            self.dismiss(None)                            # nothing typed, nothing picked: as it was

    @on(OptionList.OptionSelected)
    def _picked(self, ev: OptionList.OptionSelected) -> None:
        if ev.option_index < len(self.shown):
            self.dismiss(self.shown[ev.option_index].value)


class Review(ModalScreen[str | None]):
    """What an edit would do, before it is made. Gives the note typed with it, or None."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "dismiss(None)", "cancel"), Binding("up", "scroll_plan(-1)", show=False), Binding("down", "scroll_plan(1)", show=False),
        Binding("pageup", "scroll_plan(-8)", show=False), Binding("pagedown", "scroll_plan(8)", show=False)]
    DEFAULT_CSS = f"""
    Review {{ align: center middle; background: {CANVAS} 60%; }}
    Review > Vertical {{ width: 86; max-width: 98%; height: auto; max-height: 96%; padding: 0 1; background: {PANEL};
                         border: round {ACCENT}; }}
    Review .title {{ padding: 0 1; margin-bottom: 1; }}
    Review VerticalScroll {{ height: auto; max-height: 24; padding: 0 1; margin-bottom: 1; }}
    Review Horizontal {{ height: 3; }}
    Review Button {{ margin-right: 2; }}
    """

    def __init__(self, title: str, view: RenderableType, does: str = "Save", danger: bool = False):
        super().__init__()
        self.says, self.view, self.does, self.danger = title, view, does, danger

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text(self.says, style=f"bold {INK}"), classes="title")
            yield VerticalScroll(Static(self.view, id="plan"), can_focus=False)
            yield Input(placeholder="why (optional): kept with the edit")
            with Horizontal():
                yield Button(self.does, id="yes", variant="error" if self.danger else "primary")
                yield Button("Cancel", id="no")

    def on_mount(self) -> None:
        self.query_one(Input).focus()
        self.on_resize()

    def on_resize(self) -> None:
        """a long plan scrolls, and the buttons stay in sight"""
        self.query_one(VerticalScroll).styles.max_height = max(3, min(24, self.size.height - 14))

    def action_scroll_plan(self, by: int) -> None:
        self.query_one(VerticalScroll).scroll_relative(y=by, animate=False)

    @on(Input.Submitted)
    def _entered(self, ev: Input.Submitted) -> None:
        self.dismiss(ev.value.strip())

    @on(Button.Pressed)
    def _pressed(self, ev: Button.Pressed) -> None:
        self.dismiss(self.query_one(Input).value.strip() if ev.button.id == "yes" else None)


# ---------------------------------------------------------------------------------------------- one thing

class Row(NamedTuple):
    what: str                          # value, new value, relation, new relation, away, or "" for a heading
    key: Any
    text: Text


class EditScreen(Screen[None]):
    """One thing: each value with where it comes from, and its relations. Everything on it can be changed."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("enter", "change", "change", priority=True, show=False),       # all of them are on the line of choices
        Binding("plus", "add_relation", "relate", show=False),
        Binding("m", "move", "move", show=False),
        Binding("d", "drop", "take away", show=False),
        Binding("t", "retire", "retire", show=False),
        Binding("u", "undo", "undo", show=False),
        Binding("escape", "leave", "back", show=False),
    ]
    DEFAULT_CSS = f"""
    EditScreen {{ background: {CANVAS}; }}
    EditScreen #edit-head {{ height: auto; padding: 0 1; background: {PANEL}; }}
    EditScreen #edit-choices {{ height: auto; padding: 0 1; background: {PANEL}; }}
    EditScreen OptionList {{ height: 1fr; border: round {LINE}; background: {CANVAS}; padding: 0 1; }}
    EditScreen OptionList:focus {{ border: round {ACCENT}; }}
    EditScreen OptionList > .option-list--option-highlighted {{ background: {ACCENT_SOFT}; color: {INK}; text-style: none; }}
    EditScreen OptionList > .option-list--option-disabled {{ color: {DIM}; }}
    EditScreen #edit-status {{ height: auto; max-height: 4; padding: 0 1; background: {PANEL}; }}
    """

    def __init__(self, up: Upkeep, eid: str):
        super().__init__()
        self.up, self.eid = up, eid
        self.e: dict = {}
        self.rows: list[Row] = []

    def compose(self) -> ComposeResult:
        yield Static(Text(self.eid, style=ACCENT), id="edit-head")
        yield Choices(id="edit-choices")
        yield OptionList(id="edit-rows")
        yield Static(id="edit-status")

    def on_mount(self) -> None:
        self.say("enter or a tap changes the highlighted line")
        self.query_one(OptionList).focus()
        self.show_choices()
        self.reload()

    def on_resize(self) -> None:
        self.show_choices()
        if self.e:
            self._show()

    def choices(self) -> list[Text]:
        """every key, always in the same place. One with nothing to act on in the highlighted line is quiet, and says why when used"""
        what, key, _ = self._here()
        ours = what == "value" and key in (self.e.get("overrides") or {})
        return [C.choice(k, "", (says, False, f"screen.{does}"), quiet=not on) for k, says, does, on in (
            ("enter", "Change this line", "change", bool(what)),
            ("+", "Relate it to something", "add_relation", bool(self.e)),
            ("m", "Move it", "move", what == "relation"),
            ("d", "Take this line away", "drop", what == "relation" or ours),
            ("t", "Retire it", "retire", bool(self.e)),
            ("u", "Undo", "undo", bool(self.up.made)),
            ("esc", "Back", "leave", True))]

    def show_choices(self) -> None:
        for w in self.query("#edit-choices").results(Static):
            w.update(C.choice_lines(self.choices(), self.size.width - 2))

    @on(OptionList.OptionHighlighted)
    def _moved(self) -> None:
        self.show_choices()

    def say(self, msg: str, style: str = DIM) -> None:
        for w in self.query("#edit-status").results(Static):       # none when an answer comes after the screen was left
            w.update(Text(msg, style=style))

    def reload(self, note: str = "") -> None:
        """read the thing again. note: what to say when that fails too"""
        self.run_worker(self._read(note), exclusive=True, group="read")

    async def _read(self, note: str = "") -> None:
        try:
            self.e = await self.up.call(self.up.lt.entity, self.eid)
        except (LatticeError, OSError) as ex:                           # retired since, or the server is away
            self.say(note or str(ex), WARN)
            return
        self.eid = self.e["id"]
        self._show()

    def _show(self) -> None:
        if not self.query("#edit-rows") or not self.query("#edit-head"):
            return
        e = self.e
        self.query_one("#edit-head", Static).update(Text.assemble(
            (e.get("name") or e["id"], f"bold {INK}"), ("  " + (e.get("kind") or "no kind"), INK), ("  " + e["id"], ACCENT),
            ("  " + ", ".join(m["ref"] for m in e.get("members") or []), DIM)))
        ol = self.query_one(OptionList)
        at = ol.highlighted
        was = self.rows[at][:2] if at is not None and at < len(self.rows) else None
        self.rows = thing_rows(e)
        ol.clear_options()
        ol.add_options([Option(r.text, disabled=not r.what) for r in self.rows])
        same = next((i for i, r in enumerate(self.rows) if r[:2] == was), None)
        ol.highlighted = same if same is not None else next(
            (i for i in range(min(at or 0, len(self.rows) - 1), len(self.rows)) if self.rows[i].what), 1)

    def _here(self) -> Row:
        i = self.query_one(OptionList).highlighted
        return self.rows[i] if i is not None and i < len(self.rows) else Row("", None, Text(""))

    @on(OptionList.OptionSelected)
    def _tapped(self) -> None:
        self.action_change()

    def action_change(self) -> None:
        what, key, _ = self._here()
        flows: dict[str, Callable[[], Awaitable[Any]]] = {
            "value": lambda: self.up.change_value(self.e, key), "new value": lambda: self.up.new_value(self.e),
            "relation": lambda: self.up.change_relation(self._relation(key)), "new relation": lambda: self.up.relate([self.e]),
            "away": lambda: self.up.save([{"do": "restore", "relation": key_of(key)}])}
        if self.e and what:
            self.up.start(flows[what]())

    def _relation(self, rid: int) -> dict:
        return next(r for r in self.e["relations"] if r["id"] == rid)

    def action_add_relation(self) -> None:
        if self.e:
            self.up.start(self.up.relate([self.e]))

    def action_move(self) -> None:
        what, key, _ = self._here()
        if what != "relation":
            self.say("m moves this thing from one relation to another: pick the relation first", WARN)
            return
        self.up.start(self.up.relate([self.e], self._relation(key)))

    def action_drop(self) -> None:
        what, key, _ = self._here()
        if what == "relation":
            self.up.start(self.up.save([{"do": "unrelate", "relation": key}]))
        elif what == "away":
            self.say("it is taken away already: enter puts it back", WARN)
        elif what == "value" and key in (self.e.get("overrides") or {}):
            self.up.start(self.up.save([{"do": "set", "thing": self.eid, "fields": {key: None}}]))
        elif what == "value":
            self.say(f"a source says {key}, so it can't be taken away: enter sets another value over it", WARN)

    def action_retire(self) -> None:
        if self.e:
            self.up.start(self.up.retire([self.e]))

    def action_undo(self) -> None:
        self.up.start(self.up.undo())

    def action_leave(self) -> None:
        self.dismiss(None)


def key_of(ref: tuple[str, str]) -> dict:
    return {"source": ref[0], "key": ref[1]}


def _source(v: dict) -> str:
    return ("by hand" + (f", {v['by']}" if v.get("by") else "")) if v["source"] == HAND else str(v["source"])


def relation_text(r: dict, eid: str, pad: int = 0) -> Text:
    out = r.get("from_entity") == eid
    side = "to" if out else "from"
    today = time.strftime("%Y-%m-%d")
    over = bool(r.get("valid_to")) and r["valid_to"][:10] <= today
    t = Text.assemble(("→ " if out else "← ", ACCENT), (f"{r['type']:<{pad}}  ", DIM), (str(r.get(f"{side}_name") or r.get(f"{side}_entity") or r[side]),
                                                                              DIM if over else INK))
    if not r.get(f"{side}_entity"):
        t.append("  not there now", style=WARN)           # retired, or never sent
    dates = " ".join(f"{word} {r[k]}" for word, k in (("since", "valid_from"), ("until", "valid_to")) if r.get(k))
    more = "  ".join([*([dates] if dates else []), *(f"{k}={value_text(v)}" for k, v in (r.get("attributes") or {}).items())])
    if more:
        t.append(f"  {more}", style=DIM if over else INK)
    if r["source"] == HAND:
        t.append(f"  {_source(r)}", style=ACCENT)
    elif r.get("corrected"):
        t.append(f"  {r['source']}, corrected" + (f" by {r['corrected']['by']}" if r["corrected"]["by"] else ""), style=ACCENT)
    else:
        t.append(f"  {r['source']}", style=DIM)
    return t


def thing_rows(e: dict) -> list[Row]:
    """a thing's lines: its values, then its relations, then what was taken away"""
    rows = [Row("", None, Text("Values", style=f"bold {ACCENT}"))]
    fields = list(e.get("values") or {})
    pad = min(18, max([len(f) for f in fields] or [0])) + 2
    for f in fields:
        v = e["values"][f]
        t = Text.assemble((f"{f:<{pad}}", DIM), (value_text(v["value"]), INK), (f"  {_source(v)}", ACCENT if v["source"] == HAND else DIM))
        others = dict.fromkeys(f"{s['source']} says {value_text(s['value'])}" for s in v["said"] if s["value"] != v["value"])
        if others:
            t.append("  ● " + ", ".join(others), style=WARN if f in (e.get("conflicts") or {}) and v["source"] != HAND else DIM)
        rows.append(Row("value", f, t))
    rows.append(Row("new value", None, Text("+ another value", style=GOOD)))
    rels = e.get("relations") or []
    total = e.get("relations_total", len(rels))
    rows += [Row("", None, Text("")), Row("", None, Text.assemble(("Relations", f"bold {ACCENT}"),
                                                                 (f"  {len(rels)} of {total}" if total > len(rels) else "", DIM)))]
    pad = max([len(r["type"]) for r in [*rels, *(e.get("taken_away") or [])]] or [0])
    rows += [Row("relation", r["id"], relation_text(r, e["id"], pad)) for r in
             sorted(rels, key=lambda r: (r["from_entity"] != e["id"], r["type"], str(r.get("to_name")), str(r.get("from_name"))))]
    rows.append(Row("new relation", None, Text("+ relate it to something", style=GOOD)))
    if e.get("taken_away"):
        rows += [Row("", None, Text("")), Row("", None, Text("Taken away by hand: enter puts one back", style=f"bold {ACCENT}"))]
    for a in e.get("taken_away") or []:
        out = a["from"]["thing"] == e["id"]
        other = a["to" if out else "from"]
        rows.append(Row("away", (a["source"], a["key"]), Text.assemble(
            ("→ " if out else "← ", DIM), (f"{a['type']:<{pad}}  {other['name'] or other['thing']}", f"strike {DIM}"),
            (f"  {a['source']} says it" + (f"; taken away by {a['by']}" if a["by"] else ""), DIM))))
    return rows


# ---------------------------------------------------------------------------------------------- the jobs

class Upkeep:
    """What a person does to keep things right, one method a job. Each runs as a worker of the app, asks what it needs to know
    and makes one edit."""

    def __init__(self, app: LatticeTUI):
        self.app = app
        self.made: list[int] = []                         # the edits made since the console was opened, for u
        self.calls = 0                                    # reads and writes that are on their way
        self.job: Any = None                              # the one under way
        self.touched = False                              # something changed since the main screen was last read

    @property
    def lt(self) -> Any:
        return self.app.lt

    @property
    def screen(self) -> EditScreen | None:
        return self.app.screen if isinstance(self.app.screen, EditScreen) else None

    def start(self, job: Any) -> None:
        """one job at a time: another key while an answer is on its way must not leave a change unseen, or undo the one before it"""
        if self.job and not self.job.is_finished:
            job.close()
            self.say("still waiting for Lattice: press it again in a moment", WARN)
            return
        self.job = self.app.run_worker(self._run(job), group="job", exit_on_error=False)

    async def _run(self, job: Awaitable[None]) -> None:
        try:
            await job
        except Exception as e:  # noqa: BLE001             # refused, or the server is away: said, and nothing changed
            self.say(str(e), BAD)

    async def call(self, fn: Callable, *args: Any, **kw: Any) -> Any:
        self.calls += 1
        try:
            return await asyncio.to_thread(fn, *args, **kw)
        finally:
            self.calls -= 1

    async def ask(self, screen: ModalScreen[Any]) -> Any:
        return await self.app.push_screen_wait(screen)

    def say(self, msg: str, style: str = DIM) -> None:
        if self.screen:
            self.screen.say(msg, style)
        else:
            self.app.say(msg, style)

    def no_answer(self, what: str, e: Exception) -> None:
        """the server took a change and gave no answer, which doesn't say that nothing happened"""
        note = f"No answer from Lattice, so this may have been {what} or not: History (6) says. {e}"
        if self.screen:
            self.refresh(note)
        else:
            note += ". r reads the list again"            # not by itself: when that fails too, all it says is that
        self.say(note, BAD)

    def refresh(self, note: str = "") -> None:
        """what is on screen again, from Lattice; the main screen's lists once it shows"""
        if self.screen:
            self.touched = True
            self.screen.reload(note)
        else:
            self.touched = False
            self.app.action_refresh()

    def open(self, eid: str) -> None:
        """a thing's own screen; when it is left, what it was opened over is read again if something changed"""
        def left(_: Any) -> None:
            if self.touched:
                self.refresh()
        self.app.push_screen(EditScreen(self, eid), left)

    def offer(self, made: list[int]) -> None:
        """the edits that u can take back, and whether the line of choices offers it"""
        self.made = made
        if self.screen:
            self.screen.show_choices()
        self.app._choices()

    # ------------------------------------------------------------------ making an edit
    async def save(self, changes: list[dict], title: str = "", does: str = "Save", danger: bool = False) -> dict | None:
        """make one edit, after showing what it would do when there is a title for that"""
        why: str | None = ""
        if title:
            self.say("working out what would change…")
            plan = await self.call(self.lt.edit, changes, by=self.app.by, dry_run=True)
            why = await self.ask(Review(title, edit_view(plan), does, danger))
            if why is None:
                self.say("nothing changed")
                return None
        self.say("saving…")
        try:
            out = await self.call(self.lt.edit, changes, by=self.app.by, why=why)
        except OSError as e:
            self.no_answer("saved", e)
            return None
        if out["id"] is None:
            self.say("it was so already: nothing changed")
            return out
        self.offer([*self.made, out["id"]])
        self.refresh()
        self.say(f"{edit_words(out)}. u takes it back." + "".join(f" {w}." for w in out.get("warnings") or []), WARN if out.get("warnings") else GOOD)
        return out

    async def undo(self) -> None:
        if not self.made:
            self.say("nothing to undo in this session: z on the History tab takes any edit back", WARN)
            return
        last = self.made[-1]
        try:
            await self.call(self.lt.undo_edit, last, by=self.app.by)
        except OSError as e:
            self.no_answer("taken back", e)
            return
        except LatticeError as e:
            if "taken back already" not in str(e):
                raise
            self.offer(self.made[:-1])                    # and no further: the one before it takes another u
            self.refresh()
            self.say(f"edit {last} was taken back already", WARN)
            return
        self.offer(self.made[:-1])
        self.refresh()
        self.say(f"edit {last} taken back", GOOD)

    # ------------------------------------------------------------------ values
    async def ask_value(self, title: str, now: Any, choices: list[Choice], text: bool = False) -> Any:
        """a value: one of the choices, or what is typed. text: a name or a date stays as it is typed"""
        from .tui import parse_value
        return await self.ask(Pick(title, choices, hint="type a value, or pick one", value="" if now is None else now if isinstance(now, str) else value_text(now),
                                   typed=lambda s: Choice((s if text else parse_value(s),), Text.assemble(("set to ", DIM), (s, f"bold {INK}")))))

    async def change_value(self, e: dict, field: str) -> None:
        v = (e.get("values") or {}).get(field) or {"value": None, "source": "", "said": []}
        choices, seen = [], [v["value"]]
        for s in v["said"]:
            if s["value"] not in seen:
                seen.append(s["value"])
                choices.append(Choice((s["value"],), value_text(s["value"]), f"{s['source']} says"))
        if v["source"] == HAND:
            choices.insert(0, Choice((None,), "back to what the sources say" if v["said"] else "take it away"))
        choices += await self._usual(e.get("kind"), field, seen)
        got = await self.ask_value(f"{field} of {e.get('name') or e['id']}", v["value"], choices, text=field in ("name", "kind"))
        if got:
            await self.save([{"do": "set", "thing": e["id"], "fields": {field: got[0]}}])

    async def _usual(self, kind: str | None, field: str, seen: list) -> list[Choice]:
        """the values others of its kind have"""
        if field == "name":
            return []
        if field == "kind":
            onto = await self.call(self.lt.ontology)
            return [Choice((k,), k) for k in onto.get("kinds") or {} if k not in seen]
        used: dict = next((f for f in await self.call(self.lt.fields, kind=kind) if f["field"] == field), {"values": []})
        return [Choice((x,), value_text(x), f"used on other {kind or 'thing'}s") for x in used["values"] if x not in seen]

    async def _field(self, title: str, have: Iterable[str], used: list[dict]) -> str | None:
        have = set(have)
        got: str | None = await self.ask(Pick(
            title, [Choice(f["field"], f["field"], f"on {f['used']}", (f["field"],)) for f in used if f["field"] not in have],
            hint="a name for the value, such as room", new=True, typed=lambda s: Choice(s, Text.assemble(("a new one: ", DIM), (s, f"bold {INK}")))))
        return got

    async def new_value(self, e: dict) -> None:
        field = await self._field(f"What to say about {e.get('name') or e['id']}", e.get("values") or {}, await self.call(self.lt.fields, kind=e.get("kind")))
        if field:
            await self.change_value(e, field)

    # ------------------------------------------------------------------ relations
    async def change_relation(self, r: dict) -> None:
        attrs = r.get("attributes") or {}
        choices = [Choice("valid_from", "since", r.get("valid_from") or "no date"), Choice("valid_to", "until", r.get("valid_to") or "no date"),
                   *(Choice(("attribute", k), k, value_text(v)) for k, v in attrs.items()), Choice("new", Text("+ another detail", style=GOOD))]
        if r.get("corrected"):
            choices.append(Choice("restore", f"back to what {r['source']} says"))
        choices.append(Choice("unrelate", Text("take this relation away", style=BAD)))
        name = f"{r.get('from_name') or r['from']} {r['type']} {r.get('to_name') or r['to']}"
        what = await self.ask(Pick(name, choices))
        if what is None:
            return
        change: dict = {"do": "correct", "relation": r["id"]}
        if what in ("restore", "unrelate"):
            change["do"] = what
            change["relation"] = key_of((r["source"], r["key"]))
        elif what in ("valid_from", "valid_to"):
            got = await self.ask_value(f"{name}: {'since' if what == 'valid_from' else 'until'} when, such as 2026-12-26", r.get(what), [
                Choice((time.strftime("%Y-%m-%d"),), "today"), Choice((None,), "no date")], text=True)
            if not got:
                return
            change[what] = got[0]
        else:
            used = await self.call(self.lt.fields, relation=r["type"])
            field = what[1] if what != "new" else await self._field(f"{name}: what to say about it", attrs, used)
            if not field:
                return
            others: list = next((f["values"] for f in used if f["field"] == field), [])
            got = await self.ask_value(f"{name}: {field}", attrs.get(field), [
                *([Choice((None,), "take it away")] if field in attrs and r["source"] == HAND else []),
                *(Choice((x,), value_text(x), f"used on other {r['type']}") for x in others if x != attrs.get(field))])
            if not got:
                return
            change["attributes"] = {field: got[0]}
        await self.save([change])

    async def relate(self, things: list[dict], old: dict | None = None) -> None:
        """Relate things to one other. old: a relation of the one thing, which goes from there to the new place"""
        onto = await self.call(self.lt.ontology)
        kinds = {t.get("kind") or "" for t in things}
        us = f"{len(things)} things" if len(things) > 1 else things[0].get("name") or things[0]["id"]
        if old:
            way = (old["type"], "out" if old["from_entity"] == things[0]["id"] else "in")
        else:
            got = await self._way(onto, kinds, us, one=len(things) == 1)
            if not got:
                return
            way = got
        rtype, side = way
        spec = (onto.get("relations") or {}).get(rtype) or {}
        ours = {t["id"] for t in things}
        far = "to" if side == "out" else "from"
        at = {old[f"{far}_entity"]} if old else set()
        other = await self.ask(Pick(Text.assemble((f"{us}  ", f"bold {INK}"), ("→ " if side == "out" else "← ", ACCENT), (rtype, f"bold {INK}"), ("  which one?", DIM)),
                                    find=self._finder(spec.get(far) or [], ours | at), hint="words in its name"))
        if not other:
            return
        new = [{"do": "relate", "type": rtype, "from": t["id"] if side == "out" else other["id"], "to": other["id"] if side == "out" else t["id"]} for t in things]
        before = [old] if old else await self._places(onto, rtype, side, ours, other["id"])
        if before:
            today = time.strftime("%Y-%m-%d")
            names = sorted({str(r.get(f"{far}_name") or r[far]) for r in before})
            moving = len({r[f"{'from' if side == 'out' else 'to'}_entity"] for r in before})
            who = us if len(things) == 1 else f"{moving} of them"
            there = names[0] + (f" and {len(names) - 1} more" if len(names) > 1 else "")
            says = (f"{who} {'is' if moving == 1 else 'are'} {rtype} {there} now" if side == "out" else
                    f"{there} {'is' if len(names) == 1 else 'are'} {rtype} {us if len(things) == 1 else 'some of them'} now")
            what = await self.ask(Pick(says, [
                    Choice("moved", "It changed today" if side == "in" else f"{'It' if moving == 1 else 'They'} moved today", "the old relation ends, and history keeps it"),
                    Choice("wrong", "The old one was never so", "it is taken away"),
                    *([] if old else [Choice("both", "Keep both")])]))
            if not what:
                return
            if what == "moved":
                new = [{**c, "valid_from": today} for c in new] + [{"do": "correct", "relation": r["id"], "valid_to": today} for r in before]
            elif what == "wrong":
                new += [{"do": "unrelate", "relation": r["id"]} for r in before]
        await self.save(new, title=f"Relate {us} to {other['name']}?" if len(things) > 1 else "")

    async def _way(self, onto: dict, kinds: set[str], us: str, one: bool) -> tuple[str, str] | None:
        """which relation, of the types the ontology allows for these kinds, and from which side"""
        choices = []
        for side, near, far, arrow in (("out", "from", "to", "→"), ("in", "to", "from", "←")):
            for name, spec in sorted((onto.get("relations") or {}).items()):
                spec = spec or {}
                if not spec.get(near) or kinds <= set(spec[near]):
                    others = ", ".join(spec.get(far) or ["anything"])
                    choices.append(Choice((name, side), Text.assemble((f"{arrow} ", ACCENT), (name, INK)), ("to " if side == "out" else "from ") + others, (name,)))
        free = not onto.get("strict")
        got: tuple[str, str] | None = await self.ask(Pick(
            f"How {'is' if one else 'are'} {us} related?", choices, hint="a relation" if choices else "a word for the relation, such as part_of",
            new=True, typed=(lambda s: Choice((s.replace(" ", "_"), "out"), Text.assemble(("→ ", ACCENT), (s.replace(" ", "_"), INK)), "a new type")) if free else None))
        return got

    def _finder(self, kinds: list[str], leave_out: set[str]) -> Find:
        def listed(out: list[dict], text: str) -> list[Choice]:
            out = [e for e in out if e["id"] not in leave_out]
            return [thing_choice(e) for e in sorted(out, key=lambda e: (not (e.get("name") or "").lower().startswith(text.lower()), e.get("name") or ""))[:FOUND]]

        async def find(text: str) -> list[Choice]:
            out: list[dict] = []
            if len(kinds) > KINDS_EACH:
                got = await self.call(self.lt.entities, q=text or None, limit=1000)
                if got["total"] <= len(got["entities"]):
                    return listed([e for e in got["entities"] if e["kind"] in kinds], text)
            for k in kinds or [""]:
                out += (await self.call(self.lt.entities, kind=k or None, q=text or None, limit=FOUND))["entities"]
            return listed(out, text)
        return find

    async def _places(self, onto: dict, rtype: str, side: str, ours: set[str], other: str) -> list[dict]:
        """where the things are now, when this relation says where they are in a hierarchy that has one place for each"""
        for name, spec in (onto.get("hierarchies") or {}).items():
            types = spec.get("relations") or [spec.get("relation") or name]
            if rtype in types and spec.get("single_parent", True) and (side == "out") == (spec.get("direction", "up") == "up"):
                near, far = ("from", "to") if side == "out" else ("to", "from")
                today = time.strftime("%Y-%m-%d")
                rels = []
                for t in types:
                    rels += (await self.call(self.lt.relations, type=t, limit=10 ** 6))["relations"] if len(ours) > 1 else (
                        await self.call(self.lt.relations, entity=next(iter(ours)), type=t))["relations"]
                return [r for r in rels if r[f"{near}_entity"] in ours and r[f"{far}_entity"] and r[f"{far}_entity"] != other
                        and not (r.get("valid_to") and r["valid_to"][:10] <= today)]
        return []

    # ------------------------------------------------------------------ things
    async def new_thing(self) -> None:
        """a thing no source knows, unless it turns out to be there already"""
        onto = await self.call(self.lt.ontology)
        free = not onto.get("strict")
        kinds = [Choice((k,), (s or {}).get("label") or k, k if (s or {}).get("label") else "", (k, (s or {}).get("label") or k)) for k, s in (onto.get("kinds") or {}).items()]
        kind = await self.ask(Pick("A new thing: what is it?", kinds, hint="a kind", new=True, typed=(lambda s: Choice((s,), s, "a new kind")) if free else None))
        if not kind:
            return
        got = await self.ask(Pick(Text.assemble((f"A new {kind[0]}: ", f"bold {INK}"), ("its name? What is there already is listed as you type", DIM)),
                                  find=self._finder([], set()), hint="its name",
                                  typed=lambda s: Choice((s,), Text.assemble(("add ", GOOD), (s, f"bold {INK}")), "as a new thing")))
        if not got:
            return
        if isinstance(got, dict):                         # it was there
            self.open(got["id"])
            return
        change: dict = {"do": "add", "kind": kind[0], "name": got[0]}
        schemes = [Choice(k, k) for k in onto.get("identifiers") or {}]
        scheme = await self.ask(Pick(f"Does {got[0]} have an identifier? A source that sends the same one later joins it",
                                     [Choice("", "no, add it now"), *schemes], hint="an identifier")) if schemes else ""
        if scheme is None:
            return
        if scheme:
            value = await self.ask_value(f"{scheme} of {got[0]}", None, [], text=True)
            if not value:
                return
            change["identifiers"] = {scheme: value[0]}
        out = await self.save([change])
        if out:
            self.open(out["changes"][0]["thing"])

    async def retire(self, things: list[dict]) -> None:
        us = f"{len(things)} things" if len(things) > 1 else things[0].get("name") or things[0]["id"]
        own = self.screen
        out = await self.save([{"do": "retire", "thing": t["id"]} for t in things], title=f"Retire {us}? No load brings it back" if len(things) == 1 else
                              f"Retire {us}? No load brings them back", does="Retire", danger=True)
        if not out or not out["id"]:
            return
        self.app.unmark(t["id"] for t in things)
        if own and own.is_attached:
            self.touched = True
            await own.dismiss(None)                       # it isn't there any more
        lost = {r["thing"] for c in out["changes"] for r in c.get("relations") or []}
        self.say(f"{edit_words(out)}. u takes it back." + (f" {len(lost)} other thing{'s' * (len(lost) != 1)} had a relation with "
                                                           f"{'it' if len(things) == 1 else 'them'}: w lists what is retired." if lost else ""), GOOD)

    async def retired(self) -> None:
        """what people retired: what it was, what still sends it, and the way back"""
        while True:
            rows = await self.call(self.lt.retired)
            if not rows:
                self.say("nothing was retired by hand")
                return
            r = await self.ask(Pick("Retired by hand", [
                Choice(r, Text.assemble((r["name"] or r["id"], INK), (f"  {r['kind']}", DIM)),
                       "  ".join(x for x in (C._when(r["at"])[:10], r["by"], r["why"], still_sent(r)) if x)) for r in rows]))
            if not r:
                return
            also = [x["name"] or x["id"] for x in rows if x["edit"] == r["edit"] and x is not r]
            got = await self.ask(Pick(
                Text.assemble((r["name"] or r["id"], f"bold {INK}"), (f"  {r['kind']}  {', '.join(r['records'])}", DIM)),
                [Choice("back", "Bring it back", f"takes edit {r['edit']} back" + (f", so {len(also)} more come back: {C._fit(', '.join(also), 60)}" if also else "")),
                 *(Choice((x["thing"],), Text.assemble(("→ " if x["way"] == "out" else "← ", ACCENT), (f"{x['type']}  ", DIM), (x["name"] or x["thing"], INK)),
                          "it had this: look at that thing") for x in r["relations"])]))
            if got == "back":
                await self.call(self.lt.undo_edit, r["edit"], by=self.app.by)
                self.offer([m for m in self.made if m != r["edit"]])
                self.refresh()
                self.say(f"{r['name'] or r['id']} is back", GOOD)
                return
            if got:
                self.open(got[0])
                return

    # ------------------------------------------------------------------ many at once
    async def many(self, things: list[dict]) -> None:
        """one change on every marked thing"""
        try:
            await self._many(things)
        except LatticeError as e:
            gone = set(re.findall(r"changes\[\d+\]: (\S+) names no entity", str(e))) | set(re.findall(r"entity (\S+) was retired", str(e)))
            gone &= {t["id"] for t in things}
            if not gone:
                raise
            self.app.unmark(gone)
            names = ", ".join(t.get("name") or t["id"] for t in things if t["id"] in gone)
            self.say(f"Nothing changed: {names} {'is' if len(gone) == 1 else 'are'} not there any more. The rest is still marked: e tries again", WARN)

    async def _many(self, things: list[dict]) -> None:
        kinds = {t.get("kind") or "" for t in things}
        what = await self.ask(Pick(f"{len(things)} things marked ({', '.join(sorted(k or 'no kind' for k in kinds))})", [
            Choice("set", "Set one value on all of them"), Choice("relate", "Relate all of them to one thing", "or move them there"),
            Choice("retire", Text("Retire all of them", style=BAD)), Choice("clear", "Clear the marks")]))
        if what == "clear":
            self.app.unmark()
        elif what == "retire":
            await self.retire(things)
        elif what == "relate":
            await self.relate(things)
        elif what == "set":
            kind = next(iter(kinds)) if len(kinds) == 1 else None
            used = await self.call(self.lt.fields, kind=kind)
            field = await self._field(f"Which value of {len(things)} things?", (), used)
            if not field:
                return
            choices = [Choice((x,), value_text(x), "in use") for x in next((f["values"] for f in used if f["field"] == field), [])]
            got = await self.ask_value(f"{field} of {len(things)} things", None, [*choices, Choice((None,), "back to what the sources say")], text=field in ("name", "kind"))
            if got:
                await self.save([{"do": "set", "thing": t["id"], "fields": {field: got[0]}} for t in things], title=f"Set {field} on {len(things)} things?")


def thing_choice(e: dict) -> Choice:
    return Choice(e, Text.assemble((e.get("name") or e["id"], INK), (f"  {e.get('kind') or 'no kind'}", DIM)), ", ".join(e.get("sources") or []))


def still_sent(r: dict) -> str:
    """which sources still have a retired thing"""
    who = sorted({ref.split(":", 1)[0] for ref in r["still_sent"]})
    return f"{', '.join(who)} still send{'s' if len(who) == 1 else ''} it" if who else ""


def undo_view(e: dict) -> Group:
    """an edit, before it is taken back"""
    return Group(Text(f"{e['by'] or 'someone'}, {C._when(e['at'])}" + (f": {e['why']}" if e["why"] else ""), style=DIM), Text(""), edit_view(e, most=12))
