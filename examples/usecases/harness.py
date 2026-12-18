"""Run a use case through Lattice's three workflows and score it against the truth.

Every use case is a directory with the same shape, so one harness runs them all and nothing in it knows a domain:

    <use case>/
      scenario.yaml        what to run and what must hold afterwards
      ontology.yaml        the namespace's ontology, as its client would keep it
      generate.py          writes data/ (deterministic: the same files every time)
      data/<NN-name>/<source>.json   one source's full set at one sync: {"records": [...], "relations": [...]}
      data/external/<system>.json    references held outside Lattice, and the thing each should name
      data/truth.json      which real thing each record describes, and what each relation should link

The truth never goes to Lattice. The harness uses it twice: to score each stage (pairwise precision and recall of the
entities, and how many relations link the right things), and as the reviewer, who answers each suggestion and splits
each wrong join the way a person who knows the things would.

The stages are the same for every use case:

    onboarding   the ontology with strict off, a trial sync of the first sync's sources with one resolve at the end,
                 the ontology report (nothing may be undeclared), then strict on and the known decisions imported
    discovery    each later sync up to scenario.review_after, one source at a time with replace, events followed
    review       suggestions answered, wrong joins split off, refusals between different things settled with a
                 decision, the scenario's overrides set
    discovery    the remaining syncs (often fixes made at the source)
    re-sync      the last sync sent again: nothing may change, and no question may come back
    consumers    the references outside systems hold (data/external/<system>.json) must each name their thing
    checks       the scenario's expectations

    python examples/usecases/harness.py                 # every use case, in one in-process Lattice
    python examples/usecases/harness.py fuzer --verbose
    python examples/usecases/harness.py --url http://localhost:8095 --token $LATTICE_TOKEN --prefix try-
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict
from math import comb

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
USE_CASES = ("homelab", "fuzer", "customers")


# ---------------------------------------------------------------------------------------------- loading
class UseCase:
    def __init__(self, name: str, root: str = HERE):
        self.name = name
        self.dir = os.path.join(root, name)
        with open(os.path.join(self.dir, "scenario.yaml")) as f:
            self.scenario = yaml.safe_load(f)
        with open(os.path.join(self.dir, self.scenario.get("ontology", "ontology.yaml"))) as f:
            self.ontology = yaml.safe_load(f)
        data = os.path.join(self.dir, "data")
        if not os.path.exists(os.path.join(data, "truth.json")):
            raise SystemExit(f"{name}: no data yet; run python {os.path.join(self.dir, 'generate.py')}")
        with open(os.path.join(data, "truth.json")) as f:
            truth = json.load(f)
        self.truth: dict[str, str] = truth["records"]                 # record ref -> the real thing's id
        self.rel_truth: dict[str, list | None] = truth["relations"]   # "source|key" -> [from thing, to thing] or None
        self.syncs = sorted(d for d in os.listdir(data) if d[:1].isdigit() and os.path.isdir(os.path.join(data, d)))
        self.external: dict[str, list] = {}
        ext = os.path.join(data, "external")
        for fn in sorted(os.listdir(ext)) if os.path.isdir(ext) else []:
            with open(os.path.join(ext, fn)) as f:
                self.external[fn[:-5]] = json.load(f)
        self.namespace = self.scenario["namespace"]

    def sync(self, name: str) -> dict[str, dict]:
        d = os.path.join(self.dir, "data", name)
        out = {}
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".json"):
                with open(os.path.join(d, fn)) as f:
                    out[fn[:-5]] = json.load(f)
        return out


# ---------------------------------------------------------------------------------------------- scoring
def rel_key(r: dict) -> str:
    return f"{r['source']}|{r['key']}"


def score(lt, uc: UseCase) -> dict:
    """the namespace as it stands, against the truth"""
    recs = lt._call("GET", "/records", params={"limit": 10 ** 6})["records"]
    cell, ent_n, tru_n = Counter(), Counter(), Counter()
    for r in recs:
        t = uc.truth.get(r["ref"])
        if t is None:
            raise AssertionError(f"{uc.name}: record {r['ref']} has no truth")
        cell[(r["entity"], t)] += 1
        ent_n[r["entity"]] += 1
        tru_n[t] += 1
    tp = sum(comb(n, 2) for n in cell.values())
    pred = sum(comb(n, 2) for n in ent_n.values())
    true = sum(comb(n, 2) for n in tru_n.values())
    # each entity's truth, by majority of its records
    members = defaultdict(Counter)
    for (e, t), n in cell.items():
        members[e][t] = n
    rels = lt._call("GET", "/relations", params={"limit": 10 ** 6})["relations"]
    linked = wrong = dangling = expected_dangling = unexpected = 0
    for r in rels:
        want = uc.rel_truth.get(rel_key(r), "?")
        if want == "?":
            raise AssertionError(f"{uc.name}: relation {rel_key(r)} has no truth")
        if want is None:
            expected_dangling += 1
            unexpected += bool(r["from_entity"] and r["to_entity"])
            continue
        if not (r["from_entity"] and r["to_entity"]):
            dangling += 1
        elif members[r["from_entity"]][want[0]] and members[r["to_entity"]][want[1]]:
            linked += 1
        else:
            wrong += 1
    should = linked + wrong + dangling
    sugg = lt.suggestions(limit=10000)
    sugg_true = sum(1 for s in sugg if _majority(members[s["a"]]) == _majority(members[s["b"]]))
    issues = Counter(i["type"] for i in lt._call("GET", "/issues")["issues"])
    kinds = Counter()
    for e in lt.entities(limit=100000)["entities"]:
        kinds[e["kind"] or "(none)"] += 1
    return {"records": len(recs), "entities": len(ent_n), "things": len(tru_n),
            "precision": round(tp / pred, 4) if pred else 1.0, "recall": round(tp / true, 4) if true else 1.0,
            "wrong_joins": sum(1 for e, c in members.items() if len(c) > 1),
            "relations": len(rels), "relations_linked": round(linked / should, 4) if should else 1.0,
            "relations_wrong": wrong, "relations_dangling": dangling, "dangling_expected": expected_dangling,
            "dangling_linked_anyway": unexpected,
            "suggestions": len(sugg), "suggestions_right": sugg_true, "issues": dict(sorted(issues.items())),
            "kinds": dict(sorted(kinds.items()))}


def _majority(c: Counter):
    return c.most_common(1)[0][0] if c else None


# ---------------------------------------------------------------------------------------------- the workflows
class Run:
    def __init__(self, lt, uc: UseCase, verbose=False, out=print):
        self.lt, self.uc, self.verbose, self.out = lt, uc, verbose, out
        self.stages: list[dict] = []
        self.events = Counter()
        self.seq = 0
        self.timings = {}
        self.failures: list[str] = []
        self.review = Counter()

    def log(self, msg):
        if self.verbose:
            self.out(f"  [{self.uc.name}] {msg}")

    def follow_events(self) -> Counter:
        got = Counter()
        while True:
            evs = self.lt.events(since=self.seq)
            if not evs:
                return got
            for ev in evs:
                got[ev["type"]] += 1
                self.seq = ev["seq"]
            self.events.update(got)

    def stage(self, name: str, **extra):
        s = {"stage": name, **score(self.lt, self.uc), **extra}
        self.stages.append(s)
        self.log(f"{name}: {s['entities']} entities for {s['things']} things, precision {s['precision']}, recall "
                 f"{s['recall']}, relations linked {s['relations_linked']}, {s['suggestions']} suggestions, issues {s['issues']}")
        return s

    def push(self, sync: str, resolve=True) -> dict:
        """one sync: every source in it, one at a time, its full set (replace)"""
        counts = Counter()
        for source, body in self.uc.sync(sync).items():
            r = self.lt.put_records(source, body.get("records", []), replace=True, resolve=resolve)
            for k in ("added", "updated", "unchanged", "removed"):
                counts[k] += r[k]
            self.lt.put_relations(source, body.get("relations", []), replace=True)
        return dict(counts)

    # -- onboarding
    def onboarding(self):
        t = time.time()
        first = self.uc.syncs[0]
        trial = {**self.uc.ontology, "strict": False}
        self.lt.put_ontology(trial)
        counts = self.push(first, resolve=False)
        self.lt.resolve()
        report = self.lt._call("GET", "/ontology/report")
        undeclared = {k: v for k, v in report["undeclared"].items() if v}
        if undeclared:
            self.failures.append(f"onboarding: undeclared in the trial sync: {undeclared}")
        if report["disallowed_relations"]:
            self.failures.append(f"onboarding: relations between kinds the ontology doesn't allow: "
                                 f"{report['disallowed_relations'][:5]}")
        self.lt.put_ontology(self.uc.ontology)          # strict, as it goes live
        for d in self.uc.scenario.get("known_decisions") or []:
            self.lt.decide(self._refs(d["a"])[0], self._refs(d["b"])[0], same=d["same"], by="migration",
                           why=d.get("why", "known before onboarding"))
        self.follow_events()
        self.timings["onboarding"] = round(time.time() - t, 2)
        return self.stage(f"onboarding ({first})", sync=counts, undeclared=undeclared)

    # -- discovery
    def discovery(self, syncs):
        for s in syncs:
            t = time.time()
            counts = self.push(s)
            evs = self.follow_events()
            self.timings[s] = round(time.time() - t, 2)
            self.stage(f"discovery ({s})", sync=counts, events=dict(evs))

    # -- review
    def _truth_of(self, eid: str) -> str | None:
        e = self.lt.entity(eid)
        c = Counter(self.uc.truth[m["ref"]] for m in e["members"])
        return _majority(c), e

    def review_suggestions(self, rounds=20):
        """a person who knows the things answers every suggestion (the truth stands in for them)"""
        for _ in range(rounds):
            sugg = self.lt.suggestions(limit=10000)
            if not sugg:
                return
            done = set()
            for s in sugg:
                if s["a"] in done or s["b"] in done:
                    continue                      # one side moved: ask again next round
                ta, ea = self._truth_of(s["a"])
                tb, eb = self._truth_of(s["b"])
                same = ta == tb
                self.lt.decide(ea["members"][0]["ref"], eb["members"][0]["ref"], same=same, by="reviewer",
                               why=f"suggestion {s['score']}: {s['reasons'][0]['identifier']}")
                self.review["same" if same else "different"] += 1
                done |= {s["a"], s["b"]}
        self.failures.append("review: suggestions still open after 20 rounds")

    def review_wrong_joins(self):
        """'Not this thing: split it off' for every record in an entity it doesn't belong to"""
        for e in self.lt.entities(limit=100000)["entities"]:
            if e["records"] < 2:
                continue
            t, full = self._truth_of(e["id"])
            keep = next(m["ref"] for m in full["members"] if self.uc.truth[m["ref"]] == t)
            for m in full["members"]:
                if self.uc.truth[m["ref"]] != t:
                    self.lt.decide(m["ref"], keep, same=False, by="reviewer", why="split: not this thing")
                    self.review["split"] += 1

    def review_issues(self):
        """a refused join between things that really are different: say so, and the issue is settled. One between
        records of the same thing is a mistake in a source, fixed there (a later sync)."""
        for i in self.lt._call("GET", "/issues")["issues"]:
            if i["type"] == "refused" and self.uc.truth[i["a"]] != self.uc.truth[i["b"]]:
                self.lt.decide(i["a"], i["b"], same=False, by="reviewer", why=f"really different: {i['why']}")
                self.review["kept_apart"] += 1

    def review_curation(self):
        for o in self.uc.scenario.get("overrides") or []:
            try:
                eid = self._one(o["ref"])
            except AssertionError as e:
                self.failures.append(f"review: override target {o['ref']}: {e}")
                continue
            self.lt.set_overrides(eid, o["fields"], by="curator")
            self.review["override"] += 1

    def review_stage(self):
        t = time.time()
        before = self.stages[-1]
        self.review_wrong_joins()
        self.review_suggestions()
        self.review_wrong_joins()             # an answer can join things that carry a wrong join with them
        self.review_suggestions()
        self.review_issues()
        self.review_curation()
        self.follow_events()
        self.timings["review"] = round(time.time() - t, 2)
        return self.stage("review", answered=dict(self.review), issues_before=before["issues"])

    # -- re-sync
    def resync(self):
        last = self.uc.syncs[-1]
        before = self.stages[-1]
        counts = self.push(last)
        evs = self.follow_events()
        s = self.stage(f"re-sync ({last})", sync=counts, events=dict(evs))
        if counts.get("added") or counts.get("updated") or counts.get("removed") or evs:
            self.failures.append(f"re-sync: sending the same sync again changed things: {counts}, events {dict(evs)}")
        if s["suggestions"] or s["entities"] != before["entities"]:
            self.failures.append(f"re-sync: questions came back ({s['suggestions']} suggestions) or entities moved")

    # -- consumers
    def consumers(self):
        """the systems that keep what things do over time (work orders, time series, orders) hold references; each
        must name the thing it's about"""
        out = {}
        for system, refs in self.uc.external.items():
            hits = self.lt.lookup_many([r["ref"] for r in refs])
            members = defaultdict(Counter)
            for x in self.lt._call("GET", "/records", params={"limit": 10 ** 6})["records"]:
                members[x["entity"]][self.uc.truth[x["ref"]]] += 1
            right = sum(1 for r in refs if isinstance(hits.get(r["ref"]), str) and members[hits[r["ref"]]][r["thing"]])
            out[system] = {"references": len(refs), "resolved_right": right}
            if right != len(refs):
                bad = [r["ref"] for r in refs if not (isinstance(hits.get(r["ref"]), str) and members[hits[r["ref"]]][r["thing"]])]
                self.failures.append(f"consumers: {system}: {len(refs) - right} of {len(refs)} references don't name "
                                     f"their thing, e.g. {bad[:3]}")
        self.stages[-1]["consumers"] = out
        return out

    # -- the whole thing
    def run(self):
        t = time.time()
        sc = self.uc.scenario
        cut = self.uc.syncs.index(sc["review_after"]) + 1 if sc.get("review_after") else len(self.uc.syncs)
        self.onboarding()
        self.discovery(self.uc.syncs[1:cut])
        self.review_stage()
        self.discovery(self.uc.syncs[cut:])
        self.resync()
        self.consumers()
        self.check()
        self.timings["total"] = round(time.time() - t, 2)
        return self

    # ------------------------------------------------------------------------------------------ checks
    def check(self):
        exp = self.uc.scenario.get("expect") or {}
        final = self.stages[-1]
        f = self.failures
        for k in ("precision", "recall", "relations_linked"):
            if k in exp and final[k] < exp[k]:
                f.append(f"final {k} {final[k]} < {exp[k]}")
        if "issues" in exp and final["issues"] != (exp["issues"] or {}):
            f.append(f"final issues {final['issues']} != {exp['issues']}")
        for k in ("suggestions", "wrong_joins", "relations_wrong", "dangling_linked_anyway"):
            if final[k] != exp.get(k, 0):
                f.append(f"final {k} {final[k]} != {exp.get(k, 0)}")
        for ev in exp.get("events") or []:
            if not self.events[ev]:
                f.append(f"no {ev} event in the whole run")
        for k, n in (exp.get("kinds") or {}).items():
            if final["kinds"].get(k, 0) != n:
                f.append(f"final kind {k}: {final['kinds'].get(k, 0)} entities, expected {n}")
        for stage, want in (exp.get("stages") or {}).items():
            got = next((s for s in self.stages if s["stage"].startswith(stage)), None)
            for k, v in (want or {}).items():
                if got is None or not _at_least(got.get(k), v):
                    f.append(f"{stage}: {k} is {None if got is None else got.get(k)}, expected {v}")
        for c in self.uc.scenario.get("checks") or []:
            try:
                why = self._check(c)
            except Exception as e:                 # a check that can't run is a failed check
                why = f"{type(e).__name__}: {e}"
            if why:
                f.append(f"check {json.dumps(c, sort_keys=True)}: {why}")

    def _refs(self, ref: str, current=True) -> list[str]:
        """'@<thing>' stands for the records of one thing in the truth (those Lattice holds now, unless current is
        False); anything else is a reference as Lattice takes it"""
        if not ref.startswith("@"):
            return [ref]
        thing, _, source = ref[1:].partition("#")           # '@<thing>#<source>': only that source's records
        held = {r["ref"] for r in self.lt._call("GET", "/records", params={"limit": 10 ** 6})["records"]} if current else None
        refs = sorted(r for r, t in self.uc.truth.items() if t == thing and (held is None or r in held)
                      and (not source or r.startswith(source + ":")))
        if not refs:
            raise AssertionError(f"no records of {ref[1:]}")
        return refs

    def _one(self, ref):
        ids = set()
        for r in self._refs(ref):
            eid = self.lt.lookup(r)
            if not eid:
                raise AssertionError(f"{r} names no single entity")
            ids.add(eid)
        if len(ids) != 1:
            raise AssertionError(f"the records of {ref} are in {len(ids)} entities")
        return ids.pop()

    def _check(self, c: dict) -> str | None:
        lt = self.lt
        if "same" in c:
            ids = {r: self.lt.lookup(x) for r in c["same"] for x in self._refs(r)}
            return None if len(set(ids.values())) == 1 else f"not one entity: {ids}"
        if "different" in c:
            ids = [self._one(r) for r in c["different"]]
            return None if len(set(ids)) == len(ids) else "some are one entity"
        if "golden" in c:
            e = lt.entity(self._one(c["golden"]))
            for k, v in c["values"].items():
                got = e[k] if k in ("name", "kind") else e["attributes"].get(k)
                if got != v:
                    return f"{k} is {got!r}, expected {v!r}"
            for k in c.get("conflicts") or []:
                if k not in e["conflicts"]:
                    return f"no conflict listed for {k}"
            return None
        if "related" in c:
            a, b = self._one(c["related"]), self._one(c["to"])
            rels = lt.relations(entity=a, type=c["type"], at=c.get("at"))["relations"]
            hit = any(r["from_entity"] == a and r["to_entity"] == b for r in rels)
            return None if hit == c.get("exists", True) else f"{'no' if hit is False else 'a'} {c['type']} relation"
        if "place" in c:
            # where a thing sits in a hierarchy: its one path, from the top down
            got = lt.path(self._one(c["place"]), hierarchy=c.get("hierarchy"))["paths"]
            want = [self._one(r) for r in c["is"]]
            if len(got) != 1:
                return f"{len(got)} paths"
            ids = [n["id"] for n in got[0]]
            return None if ids == want else f"path {[n['name'] for n in got[0]]}"
        if "path" in c:
            # follow relation types out from one thing: [part_of, part_of] -> the thing two hops up
            here = self._one(c["path"])
            for t in c["via"]:
                nb = lt.neighbors(here, depth=1, type=t, direction="out")
                outs = [r["to_entity"] for r in nb["relations"] if r["from_entity"] == here]
                if len(outs) != 1:
                    return f"{t} from {here}: {len(outs)} ends"
                here = outs[0]
            return None if here == self._one(c["reaches"]) else f"reached {here}"
        if "retired" in c:
            for r in self._refs(c["retired"], current=False):
                hits = lt._call("GET", "/lookup", params={"ref": r})["entities"]
                if hits:
                    return f"{r} still names {hits}"
            return None
        if "neighbors" in c:
            n = lt.neighbors(self._one(c["neighbors"]), depth=c.get("depth", 1), type=c.get("type"))
            got = len(n["entities"]) - 1
            return None if got >= c["at_least"] else f"{got} neighbors"
        if "kind" in c:
            e = lt.entity(self._one(c["kind"]))
            return None if e["kind"] == c["is"] else f"kind {e['kind']}"
        return f"unknown check {c}"

    def ok(self) -> bool:
        return not self.failures


def _at_least(got, want):
    if isinstance(want, dict):
        return isinstance(got, dict) and all(_at_least(got.get(k, 0), v) for k, v in want.items())
    return got is not None and got >= want


# ---------------------------------------------------------------------------------------------- a shared instance
def check_isolation(runs: list[Run], admin) -> list[str]:
    """several use cases in one Lattice: nothing may cross between namespaces"""
    f = []
    ids = {}
    for r in runs:
        mine = {e["id"] for e in r.lt.entities(limit=100000)["entities"]}
        for other, theirs in ids.items():
            if mine & theirs:
                f.append(f"{r.uc.name} and {other} share entity ids")
        ids[r.uc.name] = mine
        sources = {s["source"] for s in r.lt._call("GET", "/sources")}
        own = {src for sync in r.uc.syncs for src in r.uc.sync(sync)}
        if sources - own:
            f.append(f"{r.uc.name} holds records from sources it never sent: {sorted(sources - own)}")
    for r in runs:
        for other in runs:
            if other is r:
                continue
            # one namespace's references don't name anything in another
            probe = next(iter(other.uc.truth))
            if r.lt._call("GET", "/lookup", params={"ref": probe})["entities"]:
                f.append(f"{other.uc.name}'s record {probe} is visible in {r.uc.name}")
            eid = next(iter(ids[other.uc.name]))
            if r.lt._call("GET", "/lookup", params={"ref": eid})["entities"]:
                f.append(f"{other.uc.name}'s entity {eid} is visible in {r.uc.name}")
    names = {n["name"] for n in admin()}
    for r in runs:
        if r.uc.namespace not in names:
            f.append(f"namespace {r.uc.namespace} is not listed")
    return f


def check_tokens(runs: list[Run], url, session, tokens: dict) -> list[str]:
    """each client's token writes its own namespace and no other"""
    from lattice.client import Lattice, LatticeError

    f = []
    for r in runs:
        for other in runs:
            lt = Lattice(url, other.uc.namespace, token=tokens[r.uc.namespace], session=session, timeout=None)
            try:
                lt.put_records("probe", [{"key": "x"}])
                if other is not r:
                    f.append(f"{r.uc.name}'s token wrote to {other.uc.namespace}")
                else:
                    lt.delete_record("probe", "x")
            except LatticeError as e:
                if other is r or e.status not in (401, 403):
                    f.append(f"{r.uc.name}'s token on {other.uc.namespace}: {e}")
    return f


def report_md(runs: list[Run], isolation: list[str]) -> str:
    out = ["# Use case runs", ""]
    for r in runs:
        out += [f"## {r.uc.scenario.get('title', r.uc.name)} (`{r.uc.namespace}`)", "",
                "| Stage | Records | Entities | Things | Precision | Recall | Relations linked | Suggestions | Issues |",
                "|---|---|---|---|---|---|---|---|---|"]
        for s in r.stages:
            iss = ", ".join(f"{k} {v}" for k, v in s["issues"].items()) or "none"
            out.append(f"| {s['stage']} | {s['records']} | {s['entities']} | {s['things']} | {s['precision']} | "
                       f"{s['recall']} | {s['relations_linked']} | {s['suggestions']} ({s['suggestions_right']} right) | {iss} |")
        cons = r.stages[-1].get("consumers") or {}
        if cons:
            out += ["", "Outside systems: " + ", ".join(f"{k} {v['resolved_right']} of {v['references']} references resolved right"
                                                       for k, v in cons.items()) + "."]
        out += ["", f"Events: {', '.join(f'{k} {v}' for k, v in sorted(r.events.items()))}. "
                    f"Review: {', '.join(f'{k} {v}' for k, v in sorted(r.review.items()))}. "
                    f"Time: {r.timings.get('total')} s.", "",
                "**Result: passed.**" if r.ok() else "**Result: failed.**\n\n" + "\n".join(f"- {x}" for x in r.failures), ""]
    out += ["## One Lattice, every namespace", "",
            "**Isolation: passed.**" if not isolation else "**Isolation: failed.**\n\n" + "\n".join(f"- {x}" for x in isolation), ""]
    return "\n".join(out)


def main(argv=None):
    saved = dict(os.environ)
    try:
        return _main(argv)
    finally:                                   # the in-process tokens are only for this run
        os.environ.clear()
        os.environ.update(saved)


def _main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("use_cases", nargs="*", default=list(USE_CASES))
    p.add_argument("--url", help="a running Lattice (default: one in this process, in memory)")
    p.add_argument("--token", default=os.environ.get("LATTICE_TOKEN"))
    p.add_argument("--prefix", default="", help="put before each namespace name, for a Lattice that already has them")
    p.add_argument("--report", help="write the results as Markdown here")
    p.add_argument("--verbose", "-v", action="store_true")
    a = p.parse_args(argv)
    sys.path.insert(0, os.path.join(HERE, "..", "..", "src"))
    from lattice.client import Lattice

    tokens = {}
    if a.url:
        url, session = a.url, None
    else:
        # one Lattice for every use case, the way it runs in the homelab: the admin token for the operator and one
        # client token per project (auth.clients), so each project reaches only its own namespace
        import secrets

        from starlette.testclient import TestClient

        from lattice import config
        from lattice.app import create_app
        from lattice.store import Store
        os.environ["LATTICE_TOKEN"] = a.token = secrets.token_hex(16)
        clients = {}
        for name in a.use_cases:
            ns = a.prefix + UseCase(name).namespace
            env = f"LATTICE_{name.upper()}_TOKEN"
            os.environ[env] = tokens[ns] = secrets.token_hex(16)
            clients[name] = {"token_env": env, "namespaces": [ns]}
        cfg = config.parse({"data_dir": "/tmp", "auth": {"token_env": "LATTICE_TOKEN", "clients": clients}})
        session = TestClient(create_app(cfg, Store(":memory:")))
        url = "http://testserver"
    runs = []
    for name in a.use_cases:
        uc = UseCase(name)
        uc.namespace = a.prefix + uc.namespace
        lt = Lattice(url, uc.namespace, token=tokens.get(uc.namespace, a.token), session=session, timeout=None if session else 60)
        print(f"{name}: {len(uc.syncs)} syncs into namespace {uc.namespace}")
        runs.append(Run(lt, uc, verbose=a.verbose).run())
        r = runs[-1]
        f = r.stages[-1]
        print(f"  {f['entities']} entities for {f['things']} things, precision {f['precision']}, recall {f['recall']}, "
              f"relations linked {f['relations_linked']}, review {dict(r.review)}, {r.timings['total']} s: "
              f"{'passed' if r.ok() else 'FAILED'}")
        for x in r.failures:
            print(f"    - {x}")
    admin = Lattice(url, "x", token=a.token, session=session)
    isolation = check_isolation(runs, lambda: admin.http.get(f"{url}/api/", headers=admin.headers).json()["namespaces"])
    if tokens:
        isolation += check_tokens(runs, url, session, tokens)
    print("isolation:", "passed" if not isolation else "FAILED")
    for x in isolation:
        print(f"    - {x}")
    if a.report:
        with open(a.report, "w") as fh:
            fh.write(report_md(runs, isolation))
    return 0 if all(r.ok() for r in runs) and not isolation else 1


if __name__ == "__main__":
    sys.exit(main())
