"""What every generate.py uses to write a use case's data: syncs of per-source full sets, and the truth beside them.

    ds = Dataset(["01-first", "02-later"])
    ds.record("01-first", "erp", "pump-1", {"key": "EQ-1", "kind": "equipment", ...})
    ds.relation("01-first", "erp", {"type": "installed_at", "from": "erp:EQ-1", "to": "erp:FL-1"}, "pump-1", "tag-1")
    ds.write(os.path.join(HERE, "data"))

The thing ids ("pump-1") are the truth: which real thing a record describes. They stay in truth.json and never
reach Lattice. A relation's truth is the pair of things it should link, or None when it's meant to point at nothing.

What things do over time stays outside Lattice (work orders, time series, orders, tickets). ds.external() lists the
references those systems hold, with the thing each should name, so the run can check that they resolve.
"""
from __future__ import annotations

import json
import os
import shutil


class Dataset:
    def __init__(self, syncs: list[str]):
        self.syncs = list(syncs)
        self.data = {s: {} for s in self.syncs}
        self.truth: dict[str, str] = {}
        self.rel_truth: dict[str, list | None] = {}
        self.outside: dict[str, list] = {}

    def external(self, system: str, ref: str, thing: str, **about):
        """a reference held outside Lattice (a work order's asset, a time series' entity) that should name thing"""
        self.outside.setdefault(system, []).append({"ref": ref, "thing": thing, **about})

    def _src(self, sync, source):
        if sync not in self.data:
            raise KeyError(f"no sync {sync}")
        return self.data[sync].setdefault(source, {"records": [], "relations": []})

    def touch(self, sync: str, source: str):
        """the source is read at this sync, even if it has nothing (an empty full set removes everything it had)"""
        self._src(sync, source)

    def record(self, sync: str, source: str, thing: str, rec: dict):
        ref = f"{source}:{rec['key']}"
        if self.truth.get(ref, thing) != thing:
            raise ValueError(f"{ref} describes {self.truth[ref]} and {thing}")
        self.truth[ref] = thing
        rec = {k: v for k, v in rec.items() if v not in (None, "", {}, [])}
        self._src(sync, source)["records"].append(rec)

    def relation(self, sync: str, source: str, rel: dict, thing_from: str | None, thing_to: str | None):
        key = rel.get("key") or f"{rel['type']}|{rel['from']}|{rel['to']}"
        want = [thing_from, thing_to] if thing_from and thing_to else None
        self.rel_truth[f"{source}|{key}"] = want
        rel = {k: v for k, v in rel.items() if v not in (None, "", {})}
        self._src(sync, source)["relations"].append(rel)

    def write(self, out: str):
        if os.path.exists(out):
            shutil.rmtree(out)
        for s, sources in self.data.items():
            os.makedirs(os.path.join(out, s))
            for src, body in sources.items():
                with open(os.path.join(out, s, f"{src}.json"), "w") as f:
                    json.dump(body, f, indent=1, sort_keys=True)
                    f.write("\n")
        if self.outside:
            os.makedirs(os.path.join(out, "external"))
            for system, refs in self.outside.items():
                with open(os.path.join(out, "external", f"{system}.json"), "w") as f:
                    json.dump(refs, f, indent=1)
                    f.write("\n")
        with open(os.path.join(out, "truth.json"), "w") as f:
            json.dump({"records": dict(sorted(self.truth.items())), "relations": dict(sorted(self.rel_truth.items()))},
                      f, indent=1)
            f.write("\n")
        n = {s: (sum(len(b["records"]) for b in v.values()), sum(len(b["relations"]) for b in v.values()))
             for s, v in self.data.items()}
        for s, (r, rel) in n.items():
            print(f"  {s}: {r} records, {rel} relations from {len(self.data[s])} sources")
        print(f"  {len(set(self.truth.values()))} things behind {len(self.truth)} record keys")
