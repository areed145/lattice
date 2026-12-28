"""Entity resolution: which records describe one thing, what that thing is called and what it is. Pure: no I/O.

The engine knows nothing about any domain. Its inputs are records (what a source says about one thing: a kind, a
name, identifiers and attributes), decisions (a person's or a client's "these are the same" / "these are
different"), the namespace's ontology and the crosswalk from the last run. Its outputs are entities with stable
ids, golden attributes and the events (mint, merge, split, retire) that explain how the ids moved.

Order of work:
  1. "same" decisions join records, whatever else says.
  2. Records that share an identifier of an ``exact`` scheme join, when their clusters' kinds agree (or one names
     none yet): the check is on each whole cluster, so a record with no kind can't bridge two kinds.
     A join is refused when a "different" decision or a ``unique`` scheme forbids it; refusals are issues.
     When it is a split that refuses (one record against the rest of its thing), the rest go on to each other.
  3. Each cluster keeps the id most of its records already had (on a tie, the id of the record that came first).
     Ids are never reused: a merged id points at the one that won (merged_into), a cluster that lost every earlier
     id gets a new one.
  4. Golden values: an override set on the entity wins, then the field's source priority, then the newest record.
"""
from __future__ import annotations

import difflib
import math
import re
import secrets
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .ontology import Ontology


@dataclass
class Record:
    source: str
    key: str
    kind: str = ""
    name: str = ""
    identifiers: list = field(default_factory=list)   # [[scheme, value], ...]
    attributes: dict = field(default_factory=dict)
    observed_at: str = ""                              # ISO 8601, from the source ("" -> when Lattice got it)
    seq: int = 0                                       # arrival order: earlier records win ties

    @property
    def ref(self) -> str:
        return f"{self.source}:{self.key}"


def kinds_agree(a: str, b: str) -> bool:
    return not a or not b or a == b


def new_id() -> str:
    """'lt-' and 10 lowercase base32 characters: opaque, so an id survives a change of kind or name"""
    return "lt-" + secrets.token_hex(8)[:10]


class Groups:
    """Union-find over record refs that refuses a join a "different" pair or a unique scheme forbids."""

    def __init__(self, refs, forbid=(), unique=None, kinds=None, splits=()):
        self.parent = {r: r for r in refs}
        self.members = {r: {r} for r in refs}
        self.kinds = {r: {k} for r, k in (kinds or {}).items() if k}      # root -> the kinds its records name
        self.unique = {r: {s: set(vs) for s, vs in v.items()} for r, v in (unique or {}).items()}   # root -> {scheme: {values}}
        self.apart = {}                                                    # ref -> refs it may never join
        for a, b in forbid:
            if a in self.parent and b in self.parent:
                self.apart.setdefault(a, set()).add(b)
                self.apart.setdefault(b, set()).add(a)
        self.left: dict[str, list[set]] = {}                                # ref -> what each split left it out of
        for ref, rest in splits:
            self.left.setdefault(ref, []).append(set(rest))
        self.limits = {r: len(self.apart.get(r, ())) for r in refs}         # root -> how many pairs hold it apart

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def apart_pair(self, a, b) -> tuple[str, str] | None:
        """the two records, one on each side, that a decision keeps apart. Of several, always the same ones"""
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return None
        small = ra if len(self.members[ra]) <= len(self.members[rb]) else rb
        few, many = (ra, rb) if self.limits[ra] <= self.limits[rb] else (rb, ra)      # the shorter list to read
        pairs = ((x, y) for x in self.members[few] for y in self.apart.get(x, ()) if self.find(y) == many) if self.limits[few] else ()
        return min(((x, y) if few == small else (y, x) for x, y in pairs), default=None)

    def why_not(self, a, b) -> str | None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return None
        decided = self.apart_pair(a, b)
        if decided:
            return f"decided different: {decided[0]} and {decided[1]}"
        ua, ub = self.unique.get(ra, {}), self.unique.get(rb, {})
        for s, v in ua.items():
            if s in ub and not v & ub[s]:
                return f"two {s} values: {', '.join(sorted(v))} and {', '.join(sorted(ub[s]))}"
        return None

    def rest(self, a, b) -> list[set]:
        """a and b were refused: the records b's side was left with, for each split that took a record on a's side off
        it (none when no split says so, or when it is b's side that left)"""
        if not self.left:
            return []
        mine = self.members[self.find(b)]
        return [rest for x in self.members[self.find(a)] for rest in self.left.get(x, ()) if not rest.isdisjoint(mine)]

    def union(self, a, b, force=False) -> str | None:
        """-> None when joined (or already one), else why not"""
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return None
        if not force:
            why = self.why_not(a, b)
            if why:
                return why
        if len(self.members[ra]) < len(self.members[rb]):
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.members[ra] |= self.members.pop(rb)
        self.limits[ra] += self.limits.pop(rb)
        if rb in self.kinds:
            self.kinds.setdefault(ra, set()).update(self.kinds.pop(rb))
        merged = self.unique.pop(rb, {})
        for s, v in merged.items():
            self.unique.setdefault(ra, {}).setdefault(s, set()).update(v)
        return None

    def kinds_agree(self, a, b) -> bool:
        """do the two clusters' kinds agree? Judged on each whole cluster, not on the two records, so a record with
        no kind can't carry a pump into a motor."""
        ka, kb = self.kinds.get(self.find(a), set()), self.kinds.get(self.find(b), set())
        return not ka or not kb or bool(ka & kb)

    def clusters(self) -> list[set]:
        return list(self.members.values())


def _ts(s: str) -> float:
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except (ValueError, AttributeError):
        return 0.0


def _order(priority):
    """how to sort [(source, observed_at, seq, value)] with the winner first: listed sources, in order; then the
    newest observation; then the earliest arrival"""
    rank = {s: i for i, s in enumerate(priority)}
    return lambda v: (rank.get(v[0], len(rank)), -_ts(v[1]), v[2])


def _pick(values, priority):
    """[(source, observed_at, seq, value)] -> the winning value"""
    return min(values, key=_order(priority))[3]


def _gather(members: list[Record], onto: Ontology, get, fill: bool) -> dict[str, list]:
    """what the records say of each field: {field: [(source, observed_at, seq, value)]}. An identity_only source counts
    only where no other says anything, and only when ``fill`` or it is the entity's only kind of source"""
    alone = all(onto.identity_only(r.source) for r in members)
    full: dict[str, list] = {}
    backup: dict[str, list] = {}
    for r in members:
        for k, v in get(r):
            if v is None or v == "":
                continue
            v = onto.map_value(r.source, k, v)
            (backup if onto.identity_only(r.source) else full).setdefault(k, []).append((r.source, r.observed_at, r.seq, v))
    for k, vs in backup.items():
        if fill or alone:
            full.setdefault(k, vs)      # a name or kind no other source gives; attributes only when it's alone
    return full


def _core(r: Record):
    return ("kind", r.kind), ("name", r.name)


def _attributes(r: Record):
    return (r.attributes or {}).items()


def statements(members: list[Record], onto: Ontology) -> dict[str, list[dict]]:
    """what each source says of each field, the one the entity takes first: {field: [{source, observed_at, value}]}"""
    said = {**_gather(members, onto, _attributes, fill=False), **_gather(members, onto, _core, fill=True)}
    return {k: [{"source": s, "observed_at": at, "value": v} for s, at, _, v in sorted(vs, key=_order(onto.priority(k)))]
            for k, vs in said.items()}


def golden(members: list[Record], onto: Ontology, overrides: dict | None = None) -> dict:
    """-> {"kind", "name", "attributes", "conflicts", "sources"}

    Each source's values are read in the register's words first (``sources.<source>.values``). A source that is
    ``identity_only`` (mentions found in text, say) only gives a name or kind no other member has, and its
    attributes only while it's the entity's only source; it's never part of a conflict. A field with ``conflicts: false`` is never listed as one."""
    overrides = overrides or {}

    def choose(fieldname, values):
        if fieldname in overrides:
            return overrides[fieldname]
        return _pick(values, onto.priority(fieldname)) if values else None

    core = _gather(members, onto, _core, fill=True)
    kinds, names = core.get("kind", []), core.get("name", [])
    per_field = _gather(members, onto, _attributes, fill=False)
    attrs = {k: choose(k, vs) for k, vs in sorted(per_field.items())}
    for k, v in overrides.items():
        if k not in ("name", "kind"):
            attrs[k] = v
    conflicts = {}
    for k, vs in [("name", names), ("kind", kinds), *per_field.items()]:
        if onto.mutes(k):
            continue
        distinct = {repr(v[3]) for v in vs}
        if len(distinct) > 1:
            conflicts[k] = [{"source": s, "value": v} for s, _, _, v in vs]
    return {"kind": choose("kind", kinds) or "", "name": choose("name", names) or "", "attributes": attrs,
            "conflicts": conflicts, "sources": sorted({r.source for r in members})}


def resolve(records: list[Record], onto: Ontology, decisions=(), previous: dict | None = None,
            history: dict | None = None, overrides: dict | None = None, mint=new_id, live_ids=(), splits=()) -> dict:
    """
    records:   every record in the namespace
    decisions: [(ref, ref, same: bool)]
    splits:    [(ref, refs it was split off)]: each pair is in decisions too, as different. These only say who
               stays together, so a record that may not join the one split off tries the others it was with
    previous:  {record ref: entity id} from the last run
    history:   {entity id: merged_into or None} for every id ever minted (never reused)
    overrides: {entity id: {field: value}} set by people or clients on an entity
    live_ids:  the ids that are live now, so one whose last record was deleted since the last run is retired
    -> {"entities": {id: {...}}, "crosswalk": {ref: id}, "events": [...], "issues": [...], "merged": {id: into}}
    """
    previous, history, overrides = previous or {}, dict(history or {}), overrides or {}
    by_ref = {r.ref: r for r in records}
    unique = {}
    for r in records:
        for s, v in r.identifiers:
            if onto.scheme(s).get("unique"):
                unique.setdefault(r.ref, {}).setdefault(s, set()).add(onto.normalize(s, v))
    forbid = [(a, b) for a, b, same in decisions if not same]
    G = Groups(by_ref, forbid, unique, kinds={r.ref: r.kind for r in records}, splits=splits)
    issues = []

    for a, b, same in decisions:
        if same and a in by_ref and b in by_ref:
            G.union(a, b, force=True)

    index: dict[tuple, list[Record]] = {}
    for r in sorted(records, key=lambda r: r.seq):
        for s, v in r.identifiers:
            sc = onto.scheme(s)
            if sc["match"] != "exact":
                continue
            nv = onto.normalize(s, v)
            if nv == "":
                continue
            index.setdefault((s, nv), []).append(r)
    for (s, nv), rs in index.items():
        across = onto.scheme(s).get("across_kinds")
        for i, r in enumerate(rs):
            bridged = None                 # an earlier record whose own kind agrees, in a cluster whose kinds don't
            tried: list[list[set]] = []    # refused by splits: only records it was left with each time are tried next
            for q in rs[:i]:
                if not all(any(q.ref in rest for rest in left) for left in tried):
                    continue
                if across or G.kinds_agree(q.ref, r.ref):
                    why = G.union(q.ref, r.ref)
                    if why:
                        decided = why.startswith("decided different")
                        if not tried or not decided:
                            issues.append({"type": "refused", "a": q.ref, "b": r.ref, "identifier": [s, nv], "why": why,
                                           "decided": decided})
                        left = G.rest(q.ref, r.ref) if decided else []
                        if left:
                            tried.append(left)
                            continue
                    break
                if bridged is None and kinds_agree(q.kind, r.kind) and G.find(q.ref) != G.find(r.ref):
                    bridged = q
            else:
                if bridged is not None and not tried:
                    mine = sorted(G.kinds.get(G.find(r.ref), set())) or ["no kind"]
                    theirs = sorted(G.kinds.get(G.find(bridged.ref), set())) or ["no kind"]
                    issues.append({"type": "refused", "a": bridged.ref, "b": r.ref, "identifier": [s, nv],
                                   "why": f"kinds differ: {', '.join(theirs)} and {', '.join(mine)}", "decided": False})

    def live(i):
        seen = set()
        while history.get(i) and i not in seen:
            seen.add(i)
            i = history[i]
        return i

    clusters = sorted(G.clusters(), key=lambda c: (-len(c), min(by_ref[r].seq for r in c)))
    taken, crosswalk, entities, events, member_lists = set(), {}, {}, [], {}
    old_live = {live(i) for i in previous.values()} | {i for i in (live_ids or ()) if live(i) == i}
    for c in clusters:
        counts: dict[str, int] = {}
        first: dict[str, int] = {}                          # a tie goes to the id of the record that came first
        for r in c:
            if r in previous:
                i = live(previous[r])
                counts[i] = counts.get(i, 0) + 1
                first[i] = min(first.get(i, by_ref[r].seq), by_ref[r].seq)
        choices = sorted(counts, key=lambda i: (-counts[i], first[i], i))
        lost = [i for i in choices if i in taken]          # a bigger cluster kept that id: these records split off
        eid = next((i for i in choices if i not in taken), None)
        if eid is None:
            eid = mint()
            while eid in history or eid in taken:
                eid = mint()
            history[eid] = None
            events.append({"type": "mint", "id": eid})
        if lost:
            events.append({"type": "split", "id": eid, "from": lost})
        taken.add(eid)
        for r in c:
            crosswalk[r] = eid
        member_lists[eid] = sorted((by_ref[r] for r in c), key=lambda r: r.seq)

    # earlier ids no cluster kept: merged into where most of their records went, or retired when none remain
    merged = {}
    for i in sorted(old_live - taken):
        went: dict[str, int] = {}
        went_first: dict[str, int] = {}
        for r, j in previous.items():
            if live(j) == i and r in crosswalk:
                went[crosswalk[r]] = went.get(crosswalk[r], 0) + 1
                went_first[crosswalk[r]] = min(went_first.get(crosswalk[r], by_ref[r].seq), by_ref[r].seq)
        if went:
            into = min(went, key=lambda k: (-went[k], went_first[k], k))
            merged[i] = into
            history[i] = into
            events.append({"type": "merge", "id": i, "into": into})
        else:
            events.append({"type": "retire", "id": i})

    # golden values last, once every merge is known: an id merged in this run brings its overrides with it now
    former_overrides: dict[str, list] = {}           # live id -> merged ids whose overrides it carries
    for i in overrides:
        if live(i) != i:
            former_overrides.setdefault(live(i), []).append(i)
    for eid, members in member_lists.items():
        ov = {}
        for i in sorted(former_overrides.get(eid, ()), reverse=True):
            ov.update(overrides[i])
        ov.update(overrides.get(eid) or {})
        entities[eid] = {"id": eid, **golden(members, onto, ov), "members": [r.ref for r in members]}
    return {"entities": entities, "crosswalk": crosswalk, "events": events, "issues": issues, "merged": merged}


LOOKUP_BLOCK_MAX = 5     # with probabilistic scoring, a lookup value finds pairs only when this few entities share it


def suggestions(records: list[Record], crosswalk: dict, onto: Ontology, decisions=(), entities=None,
                limit: int = 200, model_out: dict | None = None) -> list[dict]:
    """Pairs of entities that may be one thing: they share a ``suggest`` identifier, or have close ``similar`` ones
    (and, with probabilistic scoring, a ``lookup`` one). Pairs decided different, and pairs a unique scheme keeps
    apart, are left out. With ``scoring: {model: probabilistic}`` each pair's score is its match probability over
    all its evidence (see scoring.py), and the fitted model is put in model_out."""
    probabilistic = onto.scoring["model"] == "probabilistic"
    blocking = ("suggest", "similar", "lookup") if probabilistic else ("suggest", "similar")
    by_ent: dict[str, list[Record]] = {}
    for r in records:
        if r.ref in crosswalk:
            by_ent.setdefault(crosswalk[r.ref], []).append(r)
    kind = {e: (entities or {}).get(e, {}).get("kind") or next((r.kind for r in rs if r.kind), "") for e, rs in by_ent.items()}
    apart = {frozenset((crosswalk.get(a), crosswalk.get(b))) for a, b, same in decisions if not same}
    uniq: dict[str, dict] = {}
    for e, rs in by_ent.items():
        for r in rs:
            for s, v in r.identifiers:
                if onto.scheme(s).get("unique"):
                    uniq.setdefault(e, {}).setdefault(s, set()).add(onto.normalize(s, v))

    def ok(a, b, scheme):
        if a == b or frozenset((a, b)) in apart:
            return False
        if not (onto.scheme(scheme).get("across_kinds") or kinds_agree(kind[a], kind[b])):
            return False
        ua, ub = uniq.get(a, {}), uniq.get(b, {})
        return not any(s in ub and not v & ub[s] for s, v in ua.items())

    found: dict[frozenset, dict] = {}

    def add(a, b, score, reason):
        k = frozenset((a, b))
        s = found.setdefault(k, {"a": min(a, b), "b": max(a, b), "score": 0.0, "reasons": []})
        s["score"] = max(s["score"], score)
        s["reasons"].append(reason)

    values: dict[str, dict[str, set]] = {}
    for e, rs in by_ent.items():
        for r in rs:
            for s, v in r.identifiers:
                mode = onto.scheme(s)["match"]
                if mode in blocking:
                    nv = onto.normalize(s, v)
                    if nv:
                        values.setdefault(s, {}).setdefault(nv, set()).add(e)
    for s, by_value in values.items():
        lookup = onto.scheme(s)["match"] == "lookup"
        for nv, ents in by_value.items():
            if lookup and len(ents) > LOOKUP_BLOCK_MAX:      # a value many share (a city) finds nothing worth asking
                continue
            ents = sorted(ents)
            for i, a in enumerate(ents):
                for b in ents[i + 1:]:
                    if ok(a, b, s):
                        add(a, b, 0.9, {"identifier": s, "value": nv, "match": "same"})
        if onto.scheme(s)["match"] == "similar":
            th = float(onto.scheme(s).get("threshold") or 0.88)
            for x, y, ratio in similar_pairs(by_value, th):
                for a in by_value[x]:
                    for b in by_value[y]:
                        if ok(a, b, s):
                            add(a, b, round(0.6 + 0.3 * ratio, 3), {"identifier": s, "value": [x, y], "match": "similar",
                                                                    "ratio": round(ratio, 3)})
    if probabilistic:
        _score_probabilistic(found, by_ent, kind, records, decisions, onto, model_out)
    out = sorted(found.values(), key=lambda s: (-s["score"], s["a"], s["b"]))
    return out[:limit]


def _runs(v: str, n: int) -> frozenset:
    """v's n-character runs, each numbered by its occurrence ("pu#0"), so the size of two sets' overlap counts repeats"""
    seen: dict[str, int] = {}
    out = []
    for i in range(len(v) - n + 1):
        g = v[i:i + n]
        out.append((g, seen.get(g, 0)))
        seen[g] = seen.get(g, 0) + 1
    return frozenset(out)


def _least_shared(th: float, lx: int) -> tuple[int, int]:
    """-> (q, t): any value whose ratio with a value of length lx is at least th shares at least t of its
    q-character runs (t < 1: no such bound)

    Two values with ratio r share matching blocks of M = r(|x|+|y|)/2 characters, and between two blocks at least
    one character is unmatched, so there are at most |x|+|y|-2M+1 blocks. The q-character runs inside the blocks,
    at least M - (q-1) * blocks of them, are runs both values have. With |x|+|y| at least 2|x|/(2-th) (closer in
    length or the ratio can't reach th), that's t. Three-character runs pick out fewer values, so they're used when
    they give a bound."""
    for q in (3, 2):
        t = math.ceil(((2 * q - 1) * th / 2 - (q - 1)) * 2 * lx / (2 - th) - (q - 1) - 1e-9)
        if t >= 1:
            return q, t
    return 2, 0


def similar_pairs(values, th: float) -> list[tuple]:
    """Every pair of values whose difflib ratio is at least th -> [(x, y, ratio)], the same pairs comparing every
    pair would find, without comparing every pair: a close value shares at least t of x's runs (see _least_shared),
    so it has one of x's |runs|-t+1 rarest runs (prefix filtering). Where there's no bound (short values, a
    threshold under 2/3), x is checked against every value of a possible length. difflib's quick_ratio, worked out
    as an overlap of character sets, rules out most of the rest before the real ratio is computed."""
    idx = SimilarIndex(values, th)
    out = []
    for x in sorted(idx.values):
        for y, ratio in idx.close_to(x, after=x):
            out.append((x, y, ratio))
    return out


def similar_ratio(u: str, w: str) -> float:
    """difflib's ratio for a pair, oriented as similar_pairs compares it (the later value in sorted order first), so
    a pair scores the same however it was found"""
    a, b = (u, w) if u > w else (w, u)
    return difflib.SequenceMatcher(None, a, b).ratio()


COULD_MEAN = 0.5                           # below this, words are too far from a thing to suggest it
_LOOK_ALIKE = str.maketrans("OQIL", "0011")  # letters that a drawing, a scan or a hurried hand makes look like digits


def plain(text: str) -> str:
    """a written name with only what tells it apart: 'w 1O1' and 'W-101' are the same"""
    return re.sub(r"[^A-Z0-9]", "", text.upper()).translate(_LOOK_ALIKE)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def could_mean(text: str, called: Iterable[str], description: str = "", kind: str = "") -> tuple[float, str]:
    """how likely words written elsewhere are to mean a thing, from what it is called, its description and what kind of thing it is.
    "Disposal pump" is sooner the pump than the tank that stands ahead of the disposal pump. -> (0 to 1, why)"""
    best, x, words = (0.0, ""), plain(text), _words(text)
    for name in called:
        y = plain(name)
        if text.strip().upper() == name.upper():
            return 1.0, f"it is called {name}"
        if x == y:
            best = max(best, (0.95, f"written another way, it is {name}"))
        elif y:
            best = max(best, (0.9 * similar_ratio(x, y), f"the spelling is close to {name}"))
    said = words & _words(" ".join([*called, description, kind]))
    if words and said:
        is_one = " and it is one" if _words(kind) and words >= _words(kind) else ""
        best = max(best, (0.85 * len(said) / len(words) + (0.05 if is_one else 0), f"it is described with {', '.join(sorted(said))}{is_one}"))
    return best


class SimilarIndex:
    """The values of one ``similar`` scheme, kept so the values close to one can be found without comparing it with
    every value (see :func:`similar_pairs`). Values can be added and removed as records change."""

    def __init__(self, values=(), th: float = 0.88):
        self.th = th
        self.values: set = set()
        self.chars: dict = {}
        self.runs: dict = {}               # value -> {q: its q-character runs}
        self.postings: dict = {}           # (q, run) -> the values that have it
        self.by_len: dict = {}             # length -> values
        for v in values:
            self.add(v)

    def add(self, v: str) -> None:
        if v in self.values:
            return
        self.values.add(v)
        self.chars[v] = _runs(v, 1)
        self.runs[v] = {q: _runs(v, q) for q in (2, 3)}
        for q, gs in self.runs[v].items():
            for g in gs:
                self.postings.setdefault((q, g), set()).add(v)
        self.by_len.setdefault(len(v), set()).add(v)

    def remove(self, v: str) -> None:
        if v not in self.values:
            return
        self.values.discard(v)
        for q, gs in self.runs.pop(v).items():
            for g in gs:
                ps = self.postings.get((q, g))
                if ps is not None:
                    ps.discard(v)
                    if not ps:
                        del self.postings[(q, g)]
        self.chars.pop(v)
        self.by_len[len(v)].discard(v)

    def close_to(self, x: str, after: str | None = None) -> list[tuple]:
        """-> [(y, ratio)] for every other value y in the index with similar_ratio(x, y) >= th (only y > after,
        when given)"""
        th, lx = self.th, len(x)
        lo, hi = lx * th / (2 - th) - 1e-9, (lx * (2 - th) / th if th > 0 else math.inf) + 1e-9
        q, t = _least_shared(th, lx)
        if t >= 1:
            runs = self.runs[x][q] if x in self.runs else _runs(x, q)
            if len(runs) < t:
                return []
            prefix = sorted(runs, key=lambda g: (len(self.postings.get((q, g), ())), g))[:len(runs) - t + 1]
            cands = set().union(*(self.postings.get((q, g), ()) for g in prefix))
        else:
            cands = set().union(*(vs for n, vs in self.by_len.items() if lo <= n <= hi))
        cands.discard(x)
        cx = self.chars.get(x) or _runs(x, 1)
        out = []
        for y in cands:
            if after is not None and y <= after:
                continue
            ly = len(y)
            if not lo <= ly <= hi or 2 * len(cx & self.chars[y]) < th * (lx + ly) - 1e-9:
                continue
            r = similar_ratio(x, y)
            if r >= th:
                out.append((y, r))
        return out


def _identifier_sets(rs: list[Record], onto: Ontology) -> dict:
    out: dict = {}
    for r in rs:
        for s, v in r.identifiers:
            nv = onto.normalize(s, v)
            if nv:
                out.setdefault(s, set()).add(nv)
    return out


def _score_probabilistic(found: dict, by_ent: dict, kind: dict, records: list[Record], decisions, onto: Ontology,
                         model_out: dict | None) -> None:
    """re-score the candidate pairs in place with a Fellegi-Sunter model fitted on this namespace"""
    from . import scoring
    ids = {e: _identifier_sets(rs, onto) for e, rs in by_ent.items()}
    by_ref = {r.ref: r for r in records}
    shared = [{} for _ in found]
    cands = [scoring.compare(ids[s["a"]], ids[s["b"]], onto, sh) for s, sh in zip(found.values(), shared)]
    randoms = [scoring.compare(ids[a], ids[b], onto) for a, b in scoring.random_pairs(sorted(ids), kind)]
    labeled = [(scoring.compare(_identifier_sets([by_ref[a]], onto), _identifier_sets([by_ref[b]], onto), onto), bool(same))
               for a, b, same in decisions if a in by_ref and b in by_ref]
    model = scoring.fit(cands, randoms, labeled)
    model["tf"] = scoring.term_frequencies(list(ids.values()))
    if model_out is not None:
        model_out.clear()
        model_out.update(model)
    floor = onto.scoring["suggest_above"]
    for k, s, vec, sh in list(zip(list(found), found.values(), cands, shared)):
        p, parts = scoring.score(model, vec, sh)
        if p < floor:
            del found[k]
            continue
        s["score"], s["model"], s["evidence"] = round(p, 4), "probabilistic", parts
