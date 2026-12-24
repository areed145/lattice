"""A resolve looks only at what the writes since the last one could have moved. These tests run the same random
writes against two stores, one resolving that way and one resolving the whole namespace every time, and check that
after every write they agree on everything a client can see: who is one entity, each entity's values, which ids
held, the events, issues, relation ends, lookups and the review queue."""
import json
import random

import pytest

from lattice.store import Store

ONTO = {
    "identifiers": {
        "serial": {"match": "exact", "normalize": ["upper"], "unique": True},
        "tag": {"match": "exact", "normalize": ["upper", "alnum"]},
        "email": {"match": "exact", "normalize": ["lower"], "across_kinds": True},
        "name": {"match": "suggest", "normalize": ["lower", "alnum"]},
        "label": {"match": "similar", "normalize": ["lower", "collapse"], "threshold": 0.8},
        "phone": {"match": "lookup", "normalize": ["digits"]},
    },
    "source_priority": ["sap", "crm"],
}
SOURCES = ["sap", "crm", "web"]
KINDS = ["pump", "motor", "", ""]
LABELS = ["north pump station", "north pump statoin", "south pump station", "east valve", "east valves", "motor 7",
          "motor 1", "tank farm a", "tank farm b"]


def snapshot(S: Store, ns="t") -> dict:
    """what a client sees, with entity ids replaced by the records they hold (the two stores mint different ids)"""
    crosswalk = {f"{r['source']}:{r['key']}": r["entity"] for r in S.q("SELECT source, key, entity FROM record WHERE ns=?", ns)}
    members: dict = {}
    for ref, e in crosswalk.items():
        members.setdefault(e, set()).add(ref)
    name = {e: frozenset(m) for e, m in members.items()}

    def nm(e):
        return name.get(e, e and "dead")
    ents = {}
    for r in S.q("SELECT * FROM entity WHERE ns=? AND merged_into IS NULL AND retired=0", ns):
        ents[nm(r["id"])] = (r["kind"], r["name"], r["attributes"], r["conflicts"], r["sources"], r["members"])
    rels = {(r["source"], r["rkey"]): (nm(r["from_entity"]), nm(r["to_entity"]))
            for r in S.q("SELECT source, rkey, from_entity, to_entity FROM relation WHERE ns=?", ns)}
    issues = sorted(json.dumps(i, sort_keys=True) for i in S.issues(ns, decided=True) if i["type"] != "dangling")
    dangling = sorted(i["relation"] for i in S.issues(ns) if i["type"] == "dangling")
    sugs = {}
    for x in S._open(ns):
        reasons = sorted({json.dumps(r, sort_keys=True) for r in x["reasons"]})
        sugs[frozenset((nm(x["a"]), nm(x["b"])))] = (x["score"], reasons)
    queue = {frozenset((nm(r["a"]), nm(r["b"]))): (r["score"], r["kind"]) for r in S.q("SELECT a, b, score, kind FROM queue WHERE ns=?", ns)}
    lookups = {ref: sorted(map(str, map(nm, S.lookup(ns, ref)))) for ref in
               ["serial=S1", "serial=S2", "tag=T-1", "tag=T-2", "email=a@x", "phone=5550100", "name=north"]}
    return {"entities": ents, "relations": rels, "issues": issues, "dangling": dangling, "suggestions": sugs,
            "queue": queue, "lookups": lookups}


def random_record(rnd, key, n=0):
    ids = {}
    if rnd.random() < .5:
        ids["serial"] = rnd.choice(["S1", "S2", "S3", "s1"])
    if rnd.random() < .5:
        ids["tag"] = rnd.choice(["T-1", "T-2", "t1", "T 2"])
    if rnd.random() < .3:
        ids["email"] = rnd.choice(["a@x", "A@X", "b@x"])
    if rnd.random() < .5:
        ids["name"] = rnd.choice(["North", "north", "South", "Motor"])
    if rnd.random() < .5:
        ids["label"] = rnd.choice(LABELS)
    if rnd.random() < .3:
        ids["phone"] = rnd.choice(["555 0100", "555-0101"])
    return {"key": key, "kind": rnd.choice(KINDS), "name": rnd.choice(["Ana", "Bo", "Cy", ""]), "identifiers": ids,
            "attributes": {"status": rnd.choice(["up", "down", None]), "size": rnd.choice([1, 2])},
            "observed_at": f"2026-01-01T00:{n // 60:02d}:{n % 60:02d}Z"}


def step(rnd, stores, n):
    """one random write, applied to every store the same way"""
    s0 = stores[0]
    refs = sorted(f"{r['source']}:{r['key']}" for r in s0.q("SELECT source, key FROM record WHERE ns='t'"))
    op = rnd.random()
    if op < .45 or len(refs) < 3:
        src = rnd.choice(SOURCES)
        recs = [random_record(rnd, f"k{rnd.randrange(12)}", n) for _ in range(rnd.randint(1, 3))]
        recs = list({r["key"]: r for r in recs}.values())
        for S in stores:
            S.put_records("t", recs, source=src)
    elif op < .52:
        src, key = rnd.choice(refs).split(":", 1)
        for S in stores:
            S.delete_record("t", src, key)
    elif op < .58:
        src, key = rnd.choice(refs).split(":", 1)
        row = s0.get_record("t", src, key)
        rec = {"key": f"{key}r{n}", "previous_keys": [key], "kind": row["kind"], "name": row["name"],
               "identifiers": row["identifiers"], "attributes": row["attributes"], "observed_at": row["observed_at"]}
        for S in stores:
            S.put_records("t", [rec], source=src)
    elif op < .63:
        ref = rnd.choice(refs)
        for S in stores:
            e = S.entity("t", S.resolve_one("t", ref))
            if len(e["members"]) > 1:
                out = S.split("t", e["id"], ref)
                assert out["entity"] not in out["rest"]
    elif op < .70:
        a, b = rnd.sample(refs, 2)
        same = rnd.random() < .5
        for S in stores:
            S.decide("t", a, b, same)
    elif op < .75:
        ds = s0.decisions("t")
        if ds:
            i = rnd.randrange(len(ds))
            for S in stores:
                S.undecide("t", S.decisions("t")[i]["id"])
    elif op < .82:
        ref = rnd.choice(refs)
        fields = {"status": rnd.choice(["override", None])}
        for S in stores:
            S.set_overrides("t", S.lookup("t", ref)[0], fields)
    elif op < .92:
        rels = [{"key": f"r{rnd.randrange(6)}", "type": "near",
                 "from": rnd.choice(refs + ["serial=S1", "tag=t-1", "email=a@x"]),
                 "to": rnd.choice(refs + ["serial=S2", "name=north", "crm:nobody"])}]
        for S in stores:
            S.put_relations("t", rels, source="links")
    else:
        src = rnd.choice(SOURCES)
        keep = [r for r in s0.records("t", source=src)["records"] if rnd.random() < .7]
        recs = [{k: r[k] for k in ("key", "kind", "name", "identifiers", "attributes", "observed_at")} for r in keep]
        for S in stores:
            S.put_records("t", recs, source=src, replace=True)


@pytest.mark.parametrize("seed", range(16))
def test_a_scoped_resolve_agrees_with_resolving_everything(seed):
    rnd = random.Random(seed)
    scoped, whole = Store(":memory:"), Store(":memory:")
    whole.always_full = True
    for S in (scoped, whole):
        S.set_ontology("t", ONTO)
    before = None
    for n in range(60):
        step(rnd, (scoped, whole), n)
        a, b = snapshot(scoped), snapshot(whole)
        for part in a:
            assert a[part] == b[part], (seed, n, part)
        # the same ids held: a record kept its entity id in one store exactly when it did in the other
        now = [{f"{r['source']}:{r['key']}": r["entity"] for r in S.q("SELECT source, key, entity FROM record WHERE ns='t'")}
               for S in (scoped, whole)]
        if before:
            kept = [{ref for ref in now[i] if before[i].get(ref) == now[i][ref]} for i in range(2)]
            assert kept[0] == kept[1], (seed, n)
        if "t" in scoped._live:
            assert scoped._live["t"] == scoped.q("SELECT count(*) c FROM entity WHERE ns='t' AND merged_into IS NULL AND retired=0")[0]["c"]
        ev = [sorted(e["type"] for e in S.events("t", limit=10000)) for S in (scoped, whole)]
        assert ev[0] == ev[1], (seed, n)
        before = now


def test_a_write_reads_only_what_it_could_move():
    S = Store(":memory:")
    S.set_ontology("t", ONTO)
    S.put_records("t", [{"key": f"k{i}", "kind": "pump", "identifiers": {"serial": f"S{i}"}} for i in range(500)], source="sap")
    r = S.put_records("t", [{"key": "x", "kind": "pump", "identifiers": {"serial": "S7"}}], source="crm")
    assert r["resolve"]["scope"] == {"records": 2, "entities": 1}
    assert len(S.lookup("t", "serial=S7")) == 1 and r["resolve"]["entities"] == 500


def test_writes_not_yet_resolved_survive_a_restart(tmp_path):
    path = str(tmp_path / "l.db")
    S = Store(path)
    S.set_ontology("t", ONTO)
    S.put_records("t", [{"key": "a", "identifiers": {"serial": "S1"}}], source="sap")
    S.put_records("t", [{"key": "b", "identifiers": {"serial": "S1"}}], source="crm", resolve=False)
    S.db.close()
    S = Store(path)
    r = S.resolve("t")
    assert r["scope"]["records"] == 2 and len(S.lookup("t", "serial=S1")) == 1
    assert S.lookup("t", "crm:b") == S.lookup("t", "sap:a")


def test_a_database_from_before_pending_notes_is_resolved_whole_once(tmp_path):
    path = str(tmp_path / "l.db")
    S = Store(path)
    S.put_records("t", [{"key": "a", "identifiers": {"serial": "S1"}}], source="sap")
    S.db.execute("DROP TABLE pending")
    S.db.close()
    S = Store(path)
    assert "scope" not in S.resolve("t") and "scope" in S.resolve("t")


def test_a_database_from_before_the_identifier_table_is_indexed_on_open(tmp_path):
    path = str(tmp_path / "l.db")
    S = Store(path)
    S.put_records("t", [{"key": "a", "identifiers": {"serial": "S1"}}], source="sap")
    S.db.execute("DELETE FROM record_ident")
    S.db.close()
    S = Store(path)
    assert len(S.lookup("t", "serial=S1")) == 1
