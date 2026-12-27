"""What a source's load of relations changes, and what of it stays as history.

A relation type with ``history: true`` in the ontology keeps what was so before. What a full load leaves out ends instead of
being deleted, and so does what another thing takes over under the same key. This only works it out: the store makes the change,
and a dry run counts it.
"""
from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .edits import has_ended

Key = tuple[str, str]                        # a relation's source and key
TYPE, A, B, FROM, TO = 0, 1, 2, 4, 5         # where they are in what is stored: type, from, to, attributes, valid_from, valid_to, confidence


@dataclass
class Changes:
    """what a load would do: the rows to write, the relations to delete, those that end (and when), those that go on under another
    key, and those of a type without history that were under a key one of these needs"""
    counts: dict[str, int]
    write: list[tuple] = field(default_factory=list)
    gone: list[Key] = field(default_factory=list)
    ended: list[tuple[str, str, str]] = field(default_factory=list)
    moved: list[tuple[str, str, str]] = field(default_factory=list)
    displaced: list[Key] = field(default_factory=list)


def moment(v: str | None) -> datetime | None:
    """when a date starts: a year, a month, a day or a time. None for one that can't be read"""
    v = (v or "").strip()
    try:
        d = datetime.fromisoformat({4: f"{v}-01-01", 7: f"{v}-01"}.get(len(v), v))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _a_key_each(rows: list[tuple], kept: set[str]) -> list[tuple]:
    """A source that sends every period of the same two things without keys of its own gives them all one key. The one that is
    open, or the latest, keeps it. The others have their dates added"""
    def order(r: tuple) -> tuple:
        early = datetime.min.replace(tzinfo=UTC)
        return (not r[2 + TO], moment(r[2 + FROM]) or early, moment(r[2 + TO]) or early)

    latest: dict[Key, tuple] = {}
    for r in rows:
        if r[2] in kept:
            key = (r[0], r[1])
            latest[key] = max(latest.get(key, r), r, key=order)

    def named(r: tuple) -> tuple:
        keeper = latest.get((r[0], r[1])) if r[2] in kept else None
        if keeper is None or (keeper[2 + FROM], keeper[2 + TO]) == (r[2 + FROM], r[2 + TO]):
            return r
        return (r[0], f"{r[1]}@{r[2 + FROM] or ''}/{r[2 + TO] or ''}", *r[2:])
    return [named(r) for r in rows]


def changes(rows: list[tuple], existing: dict[Key, tuple], source: str | None, replace: bool, kept: set[str],
            current: Callable[[str], str], now: datetime) -> Changes:
    """What writing these relations would change. existing: what the sources said last. kept: the types that keep their history. current: a
    record's reference as it is after renames."""
    rows = _a_key_each(rows, kept)
    today = now.date().isoformat()

    def keeps(key: Key) -> bool:
        return existing[key][TYPE] in kept

    def about(r: tuple) -> tuple:
        return (r[TYPE], current(r[A]), current(r[B]))

    def never_held(r: tuple) -> bool:
        start = moment(r[FROM])
        return start is not None and start.date() >= now.date()

    sent = {(r[0], r[1]): r[2:] for r in rows}
    beside = {(key[0], r[TYPE], end, current(r[end])) for key, r in existing.items() if keeps(key) for end in (A, B)}
    others: dict[tuple, list[Key]] = {}                    # every relation that is kept, by what it is about
    for key, r in existing.items():
        if keeps(key):
            others.setdefault((key[0], *about(r)), []).append(key)
    used: set[Key] = set()

    def same_period(old: tuple, row: tuple) -> bool:
        return about(old) == about(row) and (not row[FROM] or row[FROM] == old[FROM])

    def under_another_key(src: str, row: tuple) -> Key | None:
        """the same period as this one, whose key changed (its record was renamed, or the source numbers its rows) or which
        ended when a load missed it"""
        for key in others.get((src, *about(row)), ()):
            was, now_there = existing[key], sent.get(key)
            if key in used or (now_there and same_period(was, now_there)):
                continue
            left_out = now_there is None and replace and src == source and not has_ended(was[TO], now)
            if (row[FROM] == was[FROM] and (left_out or now_there or has_ended(was[TO], now))) if row[FROM] else \
                    (left_out or (now_there and not has_ended(was[TO], now))):
                return key
        return None

    out = Changes({"added": 0, "updated": 0, "unchanged": 0, "removed": 0})
    ending: list[Key] = []
    for full in rows:
        key, row = (full[0], full[1]), full[2:]
        old = existing.get(key)
        if row[TYPE] in kept and not (old and same_period(old, row)) and (was := under_another_key(key[0], row)):
            if old and keeps(key):
                ending.append(key)                         # what was under this key: ended, unless it too has another now
            elif old:
                out.displaced.append(key)
            used.add(was)
            out.moved.append((*was, key[1]))
            old = existing[was]
        elif old and keeps(key) and not never_held(old):
            start, end = moment(row[FROM]), moment(old[TO])
            again = has_ended(old[TO], now) and (start >= end and row[FROM] != old[FROM] if start and end else not row[FROM] and not row[TO])
            if about(old) != about(row) or again:          # another thing under the same key, or the same one back again
                ending.append(key)
                old = None
        if row[TYPE] in kept and not row[FROM]:            # no start said: the one it has, or today when it follows another
            follows = any((key[0], row[TYPE], end, current(row[end])) in beside for end in (A, B))
            row = (*row[:FROM], old[FROM] if old else today if follows and not row[TO] else None, *row[FROM + 1:])
        if old == row and existing.get(key) is old:
            out.counts["unchanged"] += 1
            continue
        out.counts["updated" if old else "added"] += 1
        out.write.append((*key, *row))

    starts: dict[tuple, list[tuple[datetime, str]]] = {}
    for written in out.write:
        src, row = written[0], written[2:]
        begins = moment(row[FROM]) if row[TYPE] in kept else None
        if begins and begins <= now:
            for side in (A, B):
                starts.setdefault((src, row[TYPE], side, current(row[side])), []).append(
                    (begins, row[FROM] if len(row[FROM]) >= 10 else begins.date().isoformat()))
    for dates in starts.values():
        dates.sort()

    def ends_on(key: Key) -> str:
        """the day the next one at either end started, or today"""
        was = existing[key]
        if has_ended(was[TO], now):
            return was[TO]
        after = []
        for end in (A, B):
            dates = starts.get((key[0], was[TYPE], end, current(was[end])), [])
            begins = moment(was[FROM])
            i = bisect_right(dates, (begins, "\uffff")) if begins else 0
            after += dates[i:i + 1]
        return min(after)[1] if after else today

    for key, was in existing.items():
        if not replace or key[0] != source or key in sent or key in used:
            continue
        over = has_ended(was[TO], now)
        if not keeps(key) or (never_held(was) and not over):
            out.gone.append(key)
        elif not over:
            ending.append(key)
    out.ended = [(*key, ends_on(key)) for key in ending if key not in used]
    out.counts["removed"] = len(out.gone) + len(out.displaced)
    if out.ended:
        out.counts["ended"] = len(out.ended)
    return out
