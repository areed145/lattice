"""Benchmark Lattice at industrial asset-register volumes.

Generates a synthetic register shaped like the Fuzer use case (examples/usecases/fuzer), scaled up by facility, and
times the store's operations in-process (no HTTP), one size per process so memory is measured cleanly.

The register, per facility: areas > units > systems > equipment tags > instrument tags (six levels under the
facility), the equipment installed at each equipment tag, and P&ID drawings per system. Five sources describe it:

  sap     functional locations (every tag) and equipment, with part_of and installed_at
  maximo  locations (equipment tags only) and assets, with installed_at; ~1% carry a wrong serial (a refused join)
  pi      historian points for instrument tags
  pid     tags read off the drawings, shown_on and flows_to
  jde     fixed assets: a description (a `similar` identifier) and, for half of them, the serial

About 15 records, 5 entities and 11 relations per equipment position; 1,000 positions per facility.

    python tools/bench_scale.py 1            # facilities (~15k records)
    python tools/bench_scale.py 7 --json     # ~100k records
"""
from __future__ import annotations

import argparse
import json
import os
import random
import resource
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from lattice.store import Store  # noqa: E402

ONTOLOGY = {
    "strict": True,
    "kinds": {k: {} for k in ("facility", "area", "unit", "system", "tag", "equipment", "document")},
    "relations": {
        "part_of": {"from": ["area", "unit", "system", "tag"], "to": ["facility", "area", "unit", "system", "tag"]},
        "installed_at": {"from": ["equipment"], "to": ["tag"], "dated": True},
        "flows_to": {"from": ["tag"], "to": ["tag"]},
        "shown_on": {"from": ["tag"], "to": ["document"]},
    },
    "identifiers": {
        "tag_key": {"match": "exact", "normalize": ["upper", "alnum"]},
        "sap_equnr": {"match": "exact", "normalize": ["digits"], "unique": True},
        "serial": {"match": "exact", "normalize": ["upper", "alnum"], "unique": True},
        "document": {"match": "exact", "normalize": ["upper", "alnum"]},
        "description": {"match": "similar", "normalize": ["lower", ["[^a-z0-9 ]", " "], "collapse"], "threshold": 0.9},
    },
    "hierarchies": {"physical": {"relations": ["part_of"], "max_depth": 8,
                                 "kinds": {"area": {"parents": ["facility"], "required": True},
                                           "unit": {"parents": ["area"], "required": True},
                                           "system": {"parents": ["unit"], "required": True},
                                           "tag": {"parents": ["system", "tag"]}}}},
    "fields": {"name": {"priority": ["sap", "maximo", "pid", "pi", "jde"]}},
    "source_priority": ["sap", "maximo", "jde", "pid", "pi"],
}
AREAS, UNITS, SYSTEMS, POSITIONS = 4, 5, 2, 25          # 4 * 5 * 2 * 25 = 1,000 equipment positions per facility
CLASSES = [("P", "pump", ["PT", "FT"]), ("V", "vessel", ["LT", "PT", "TT"]), ("E", "exchanger", ["TT", "TT"]),
           ("K", "compressor", ["PT", "TT", "VT", "FT"]), ("FV", "control valve", ["ZT"]), ("M", "motor", ["VT", "TT"])]
WORDS = ["inlet", "outlet", "booster", "transfer", "recycle", "injection", "export", "suction", "discharge", "lube oil",
         "seal gas", "cooling water", "condensate", "produced water", "fuel gas", "flare", "glycol", "amine", "instrument air"]


def generate(facilities: int, seed: int = 7) -> dict:
    """-> {source: {"records": [...], "relations": [...]}}"""
    R = random.Random(seed)
    out = {s: {"records": [], "relations": []} for s in ("sap", "maximo", "pi", "pid", "jde")}
    rec = lambda s, r: out[s]["records"].append(r)        # noqa: E731
    rel = lambda s, r: out[s]["relations"].append(r)      # noqa: E731
    equnr, serial_n, asset_n, jde_n = 10_000_000, 100_000, 1, 500_000
    for f in range(facilities):
        fac = f"F{f:03d}"
        rec("sap", {"key": f"FL/{fac}", "kind": "facility", "name": f"Facility {fac}", "identifiers": {"tag_key": fac}})
        for a in range(AREAS):
            area = f"{fac}-A{a}"
            rec("sap", {"key": f"FL/{area}", "kind": "area", "name": f"{fac} area {a}", "identifiers": {"tag_key": area}})
            rel("sap", {"key": f"po/{area}", "type": "part_of", "from": f"sap:FL/{area}", "to": f"sap:FL/{fac}"})
            for u in range(UNITS):
                unit = f"{area}{u}"
                rec("sap", {"key": f"FL/{unit}", "kind": "unit", "name": f"{fac} unit {a}{u}", "identifiers": {"tag_key": unit}})
                rel("sap", {"key": f"po/{unit}", "type": "part_of", "from": f"sap:FL/{unit}", "to": f"sap:FL/{area}"})
                for s in range(SYSTEMS):
                    sysk = f"{unit}{s}"
                    sysno = f"{a}{u}{s}"
                    dwg = f"{fac}-PID-{sysno}"
                    rec("sap", {"key": f"FL/{sysk}", "kind": "system", "name": f"{fac} system {sysno}", "identifiers": {"tag_key": sysk}})
                    rel("sap", {"key": f"po/{sysk}", "type": "part_of", "from": f"sap:FL/{sysk}", "to": f"sap:FL/{unit}"})
                    rec("pid", {"key": dwg, "kind": "document", "name": f"P&ID {dwg}", "identifiers": {"document": dwg},
                                "attributes": {"revision": "B"}})
                    prev = None
                    for p in range(POSITIONS):
                        typ, cls, instr = CLASSES[R.randrange(len(CLASSES))]
                        num = f"{sysno}{p:02d}"
                        suf = R.choice(["", "", "A", "B"])
                        key = f"{fac}{typ}{num}{suf}"
                        desc = f"{R.choice(WORDS)} {cls} {num}{suf}"
                        sap_tag = f"FL/{fac}-{typ}-{num}{suf}"
                        crit = R.choice("ABC")
                        rec("sap", {"key": sap_tag, "kind": "tag", "name": desc.capitalize(), "identifiers": {"tag_key": key},
                                    "attributes": {"class": cls, "criticality": crit, "status": "active"}})
                        rel("sap", {"key": f"po/{key}", "type": "part_of", "from": f"sap:{sap_tag}", "to": f"sap:FL/{sysk}"})
                        rec("maximo", {"key": f"LOC/{fac}/{typ}-{num}{suf}", "kind": "tag", "name": desc.upper(),
                                       "identifiers": {"tag_key": f"{fac}/{typ}-{num}{suf}"},
                                       "attributes": {"criticality": "1" if crit == "A" else "3", "site": fac}})
                        ptxt = f"{typ}-{num}{suf}"
                        rec("pid", {"key": f"{dwg}/{ptxt}", "kind": "tag", "name": ptxt, "identifiers": {"tag_key": key}})
                        rel("pid", {"key": f"so/{key}", "type": "shown_on", "from": f"pid:{dwg}/{ptxt}", "to": f"pid:{dwg}"})
                        if prev:
                            rel("pid", {"key": f"fl/{prev}>{key}", "type": "flows_to", "from": f"tag_key={prev}", "to": f"tag_key={key}"})
                        prev = key
                        # the equipment installed there
                        equnr += 1
                        serial_n += 1
                        asset_n += 1
                        jde_n += 1
                        ser = f"SN{serial_n}"
                        eq = f"EQ/{equnr}"
                        rec("sap", {"key": eq, "kind": "equipment", "name": desc.capitalize(),
                                    "identifiers": {"serial": ser, "sap_equnr": str(equnr), "description": f"{fac} {desc}"},
                                    "attributes": {"manufacturer": R.choice(["Sulzer", "Flowserve", "Ariel", "Emerson"]),
                                                   "class": cls, "status": "installed"}})
                        mser = f"SN{serial_n - 1}" if R.random() < 0.01 else ser     # a copied serial: a refused join
                        rec("maximo", {"key": f"A-{asset_n}", "kind": "equipment", "name": desc.upper(),
                                       "identifiers": {"serial": mser, "sap_equnr": str(equnr)}})
                        jids = {"description": f"{fac} {desc.upper().replace('DISCHARGE', 'DISCH')}"}
                        if R.random() < 0.5:
                            jids["serial"] = ser
                        rec("jde", {"key": str(jde_n), "kind": "equipment", "name": f"{fac} {desc.upper()}", "identifiers": jids,
                                    "attributes": {"cost_usd": R.randrange(10, 900) * 1000}})
                        since = f"20{R.randrange(10, 26)}-0{R.randrange(1, 10)}-15"
                        rel("sap", {"key": f"ia/{eq}", "type": "installed_at", "from": f"sap:{eq}", "to": f"sap:{sap_tag}", "valid_from": since})
                        rel("maximo", {"key": f"ia/A-{asset_n}", "type": "installed_at", "from": f"maximo:A-{asset_n}",
                                       "to": f"maximo:LOC/{fac}/{typ}-{num}{suf}", "valid_from": since})
                        # its instruments
                        for j, it in enumerate(instr):
                            ikey = f"{fac}{it}{num}{suf}{j}"
                            isap = f"FL/{fac}-{it}-{num}{suf}{j}"
                            rec("sap", {"key": isap, "kind": "tag", "name": f"{desc} {it}", "identifiers": {"tag_key": ikey},
                                        "attributes": {"class": "instrument"}})
                            rel("sap", {"key": f"po/{ikey}", "type": "part_of", "from": f"sap:{isap}", "to": f"sap:{sap_tag}"})
                            pt = f"{fac}.{it}{num}{suf}{j}.PV"
                            rec("pi", {"key": pt, "kind": "tag", "name": pt, "identifiers": {"tag_key": ikey}, "attributes": {"uom": "psig"}})
                            itxt = f"{it}-{num}{suf}{j}"
                            rec("pid", {"key": f"{dwg}/{itxt}", "kind": "tag", "name": itxt, "identifiers": {"tag_key": ikey}})
                            rel("pid", {"key": f"so/{ikey}", "type": "shown_on", "from": f"pid:{dwg}/{itxt}", "to": f"pid:{dwg}"})
    return out


def rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def timed(results, name, fn, n=1):
    t = time.perf_counter()
    for _ in range(n):
        v = fn()
    dt = (time.perf_counter() - t) / n
    results[name] = round(dt, 4)
    print(f"  {name:<42} {dt * 1000:>11.1f} ms   rss {rss_mb():>7.0f} MB", flush=True)
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("facilities", type=int)
    ap.add_argument("--json", help="write results here")
    ap.add_argument("--skip-slow", action="store_true", help="skip per-source pushes with a resolve each (very slow at scale)")
    a = ap.parse_args()
    res = {"facilities": a.facilities}
    t = time.perf_counter()
    data = generate(a.facilities)
    res["records"] = sum(len(v["records"]) for v in data.values())
    res["relations"] = sum(len(v["relations"]) for v in data.values())
    print(f"{a.facilities} facilities: {res['records']:,} records, {res['relations']:,} relations "
          f"(generated in {time.perf_counter() - t:.1f}s, rss {rss_mb():.0f} MB)", flush=True)
    d = tempfile.mkdtemp()
    S = Store(os.path.join(d, "lattice.db"))
    ns = "plant"
    S.set_ontology(ns, ONTOLOGY)
    base_rss = rss_mb()

    # 1. first load: every source with resolve deferred, then one resolve (onboarding)
    for src, v in data.items():
        timed(res, f"push records {src} (no resolve)", lambda: S.put_records(ns, v["records"], source=src, replace=True, resolve=False))
    for src, v in data.items():
        if v["relations"]:
            timed(res, f"push relations {src}", lambda: S.put_relations(ns, v["relations"], source=src, replace=True))
    r = timed(res, "resolve (first, mints every id)", lambda: S.resolve(ns))
    res["entities"] = r["entities"]
    res["issues"] = r["issues"]
    res["suggestions"] = len(S._suggest.get(ns, []))
    print(f"  -> {r['entities']:,} entities, {r['issues']} issues, {res['suggestions']} suggestions", flush=True)
    timed(res, "resolve (again, nothing changed)", lambda: S.resolve(ns))

    # where the time goes in a resolve
    from lattice import engine
    recs = timed(res, "  resolve: load records", lambda: S._load_records(ns))
    prev = {f"{x['source']}:{x['key']}": x["entity"] for x in S.q("SELECT source, key, entity FROM record WHERE ns=?", ns)}
    hist = {x["id"]: x["merged_into"] for x in S.q("SELECT id, merged_into FROM entity WHERE ns=?", ns)}
    out = timed(res, "  resolve: engine.resolve", lambda: engine.resolve(recs, S.ontology(ns), S._decisions(ns), prev, hist))
    timed(res, "  resolve: engine.suggestions", lambda: engine.suggestions(recs, out["crosswalk"], S.ontology(ns), S._decisions(ns), out["entities"]))
    del recs, out, prev, hist

    # 2. a weekly sync of one source with nothing changed, and with 1% changed
    timed(res, "re-sync maximo unchanged (replace)", lambda: S.put_records(ns, data["maximo"]["records"], source="maximo", replace=True))
    for x in data["maximo"]["records"][::100]:
        x["attributes"] = {**(x.get("attributes") or {}), "note": "changed"}
    timed(res, "re-sync maximo, 1% changed (resolves)", lambda: S.put_records(ns, data["maximo"]["records"], source="maximo", replace=True))

    # 3. review: answer suggestions
    sugs = S.suggestions(ns, limit=10)
    if sugs:
        timed(res, "review answer (decide + resolve)", lambda: S.decide(ns, sugs[0]["a"], sugs[0]["b"], True, by="bench"))
        timed(res, "review answer, resolve deferred", lambda: S.decide(ns, sugs[1]["a"], sugs[1]["b"], False, by="bench", resolve=False))

    # 4. reads
    keys = [x["identifiers"]["tag_key"] for x in data["sap"]["records"] if x["kind"] == "tag"]
    R = random.Random(1)
    S._changed(ns)
    timed(res, "lookup tag_key (cold: builds index)", lambda: S.lookup(ns, f"tag_key={keys[0]}"))
    timed(res, "lookup tag_key (warm)", lambda: S.lookup(ns, f"tag_key={R.choice(keys)}"), n=200)
    refs = [f"sap:{x['key']}" for x in data["sap"]["records"]]
    timed(res, "lookup record ref (uncached refs)", lambda: S._lookup(ns, R.choice(refs)), n=200)
    timed(res, "lookup tag_key (uncached refs)", lambda: S._lookup(ns, f"tag_key={R.choice(keys)}"), n=200)
    eid = S.resolve_one(ns, f"tag_key={keys[len(keys) // 2]}")
    timed(res, "lookup entity id", lambda: S.lookup(ns, eid), n=200)
    timed(res, "entity show (members + relations)", lambda: S.entity(ns, eid), n=3)
    timed(res, "find (search 'pump', 100 rows)", lambda: S.entities(ns, q="pump", limit=100), n=3)
    timed(res, "neighbors depth 1", lambda: S.neighbors(ns, eid, depth=1))
    timed(res, "neighbors depth 3", lambda: S.neighbors(ns, eid, depth=3))
    timed(res, "relations of one entity", lambda: S.relations(ns, entity=eid))
    timed(res, "ontology report", lambda: S.ontology_report(ns))

    # 5. hierarchy and the review queue
    fac = S.resolve_one(ns, "tag_key=F000")
    instr = next(x["identifiers"]["tag_key"] for x in data["sap"]["records"] if (x.get("attributes") or {}).get("class") == "instrument")
    timed(res, "tree: the tops (no ref), depth 1", lambda: S.tree(ns, depth=1, limit=25))
    timed(res, "tree: a facility, depth 2", lambda: S.tree(ns, fac, depth=2, limit=25), n=3)
    timed(res, "tree: a facility, depth 4", lambda: S.tree(ns, fac, depth=4, limit=25))
    timed(res, "path: an instrument up to its facility", lambda: S.path(ns, f"tag_key={instr}"), n=20)
    S._hier.pop(ns, None)
    c = timed(res, "hierarchy check (cold)", lambda: S.hierarchy_check(ns, "physical"))
    res["hierarchy_nodes"], res["hierarchy_problems"] = c["stats"]["nodes"], c["total"]
    timed(res, "hierarchy check (cached)", lambda: S.hierarchy_check(ns, "physical"), n=20)
    S._queue.pop(ns, None)
    q = timed(res, "queue (cold: describes every open pair)", lambda: S.queue(ns, limit=50))
    res["queue_open"] = q["open"]
    timed(res, "queue page (warm)", lambda: S.queue(ns, limit=50), n=10)
    timed(res, "queue filtered + sorted by impact", lambda: S.queue(ns, kind="equipment", band="medium", sort="impact", limit=50), n=10)
    timed(res, "queue changes since 0 (500)", lambda: S.queue_changes(ns), n=5)
    timed(res, "issues (all kinds)", lambda: S.issues(ns))
    timed(res, "namespace counts (status)", lambda: (S.entities(ns, limit=0), S.relations(ns, limit=0), S.queue(ns, limit=0)))
    exp = timed(res, "export (full copy, in memory)", lambda: S.export(ns))
    res["export_mb"] = round(len(json.dumps(exp)) / 1e6, 1)
    del exp
    res["db_mb"] = round(sum(os.path.getsize(os.path.join(d, f)) for f in os.listdir(d)) / 1e6, 1)
    res["peak_rss_mb"] = round(rss_mb())
    res["rss_before_load_mb"] = round(base_rss)
    print(f"  db {res['db_mb']} MB, export {res['export_mb']} MB, peak rss {res['peak_rss_mb']} MB", flush=True)
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res, f, indent=1)


if __name__ == "__main__":
    main()
