"""The Fuzer use case: an oil and gas asset register fused from seven sources, at two facilities.

Lattice owns identity and relationships: what exists, which records are one thing, how things connect. What
things do over time stays outside: work orders in Maximo, time series in PI, the operator log itself. Those
systems hold references that Lattice resolves (data/external/). Fuzer keeps its tag grammar, NER and scorer; it
sends what each source says, with the canonical keys its grammar computes as identifiers:

  sap      functional locations (the facility, systems, equipment and instrument tags, wells, warehouses) and
           equipment (serial, SAP equipment number) installed at them, with dates
  maximo   locations and assets (serial and, for most, the SAP equipment number)
  jde      the fixed asset register: descriptions, some serials, cost
  pi       historian points for instrument tags, as things (one the SAP register doesn't have yet)
  pid      what a P&ID reader pulls from the drawings: tags, the drawing each is on, and the process lines
  ec       Energy Components: wells, with UWI
  ner      the named entities Fuzer's NER finds in operator log entries. Each mention is a record with no kind: a
           tag key when the grammar could read one, a facility-qualified description when it couldn't. Linking a
           mention is resolving it; a mention of something the register doesn't hold stays on its own (a NIL link).

Over four syncs:
  01-first          the first load. A Maximo asset carries pump A's serial with pump B's SAP number (a refused join);
                    JDE assets join by serial or wait for review by description; mentions link by tag key or wait.
  02-next-week      a heater's SAP functional location is renumbered (previous_keys for the record, the former tag key
                    kept as a second tag_key, so Maximo, the P&ID and old log entries still link); more log entries.
  03-next-month     export pump A fails and the spare is installed in its place (installed_at closes and opens, the
                    failed pump goes to the warehouse); a flare knock-out drum is decommissioned (a status, dates and a
                    P&ID revision: nothing is deleted); a test location deleted from Maximo is the one thing retired.
                    The P&ID reader also hangs pump B's pressure transmitter on pump A: two parents, a hierarchy issue.
  04-fixes          after review: Maximo's serial is corrected, Maximo and the P&ID catch up with the renumbering, and
                    the P&ID reader puts the transmitter back under pump B alone.

    python examples/usecases/fuzer/generate.py
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from dataset import Dataset  # noqa: E402

SYNCS = ["01-first", "02-next-week", "03-next-month", "04-fixes"]
R = random.Random(2026)

FACILITIES = {"OSB": "Osprey B", "KES": "Kestrel Terminal"}
# system number -> (name, [(tag type, number, suffixes, description, equipment class, [instrument types])])
SYSTEMS = {
    "10": ("Wells and manifold", [("M", "1001", [""], "production manifold", "manifold", ["PT"])]),
    "20": ("Oil export", [("V", "2001", [""], "oil export separator", "vessel", ["LT", "PT"]),
                          ("P", "2001", ["A", "B"], "oil export pump", "pump", ["PT", "FT"]),
                          ("FQ", "2010", [""], "oil export meter", "meter", ["FT"])]),
    "21": ("Gas compression", [("V", "2101", [""], "compressor suction scrubber", "vessel", ["LT"]),
                               ("K", "2101", ["A", "B"], "gas compressor", "compressor", ["PT", "TT", "VT"]),
                               ("E", "2102", ["A", "B"], "compressor aftercooler", "heat exchanger", ["TT"])]),
    "43": ("Flare", [("V", "4301", [""], "flare knock-out drum", "vessel", ["LT"]),
                     ("P", "4302", ["A", "B"], "flare drum pump", "pump", ["PT"])]),
    "62": ("Fuel gas", [("E", "6201", [""], "fuel gas heater", "heat exchanger", ["TT"]),
                        ("V", "6202", [""], "fuel gas filter", "vessel", ["PDT"])]),
}
FLOWS = {"10": [("M1001", "20V2001")], "20": [("V2001", "P2001A"), ("V2001", "P2001B"), ("P2001A", "FQ2010"), ("P2001B", "FQ2010")],
         "21": [("V2101", "K2101A"), ("V2101", "K2101B"), ("K2101A", "E2102A"), ("K2101B", "E2102B")],
         "43": [("V4301", "P4302A"), ("V4301", "P4302B")], "62": [("E6201", "V6202")]}
MAKERS = {"pump": [("Sulzer", "SULZER PUMPS", "MSD-D 4x6x11"), ("Flowserve", "FLOWSERVE CORP", "HPX 3x4")],
          "compressor": [("Ariel", "ARIEL CORPORATION", "JGK/4")], "heat exchanger": [("Alfa Laval", "ALFA LAVAL INC", "T20")],
          "vessel": [("Sooner", "SOONER PIPE", "48in x 15ft")], "meter": [("Emerson", "EMERSON PROCESS", "Micro Motion CMF300")],
          "manifold": [("Cameron", "CAMERON INTL", "6-slot")]}
UOM = {"PT": ("psig", "barg"), "TT": ("degF", "degC"), "FT": ("bbl/d", "m3/d"), "LT": ("%", "%"), "VT": ("in/s", "mm/s"), "PDT": ("psid", "bard")}
IWORD = {"PT": "pressure", "TT": "temperature", "FT": "flow", "LT": "level", "VT": "vibration", "PDT": "differential pressure"}


def tag_str(fac, sys_, typ, num, suf, style):
    """the same tag the way each source writes it; Fuzer's grammar reads all of them as one key"""
    return {"sap": f"{fac}-{sys_}-{typ}-{num}{suf}", "maximo": f"{fac}/{sys_}/{typ}-{num}{suf}", "pi": f"{fac}.{sys_}{typ}{num}{suf}.PV",
            "pid": f"{sys_}-{typ}-{num}{suf}", "key": f"{fac}{sys_}{typ}{num}{suf}"}[style]


def main():
    ds = Dataset(SYNCS)
    tags, equipment, wells = [], [], []
    equnr = iter(range(10004700, 10009999, 7))
    serials = set()

    def serial():
        while True:
            s = f"SN{R.randrange(10000, 99999)}"
            if s not in serials:
                serials.add(s)
                return s

    for fac in FACILITIES:
        for sys_, (sname, items) in SYSTEMS.items():
            for typ, num, sufs, desc, cls, instr in items:
                for suf in sufs:
                    t = {"fac": fac, "sys": sys_, "typ": typ, "num": num, "suf": suf, "cls": cls,
                         "desc": f"{desc} {suf}".strip(), "id": f"tag/{fac}{sys_}{typ}{num}{suf}", "syncs": set(SYNCS)}
                    tags.append(t)
                    mk = MAKERS[cls][R.randrange(len(MAKERS[cls]))]
                    equipment.append({"id": f"eq/{fac}{sys_}{typ}{num}{suf}", "equnr": str(next(equnr)), "serial": serial(),
                                      "tag": t, "mfr": mk[0], "mfr_maximo": mk[1], "model": mk[2], "cls": cls, "desc": t["desc"],
                                      "fac": fac, "installed": f"20{R.randrange(15, 24)}-0{R.randrange(1, 9)}-1{R.randrange(0, 9)}",
                                      "cost": R.randrange(40, 900) * 1000, "syncs": set(SYNCS)})
                    for it in instr:
                        tags.append({"fac": fac, "sys": sys_, "typ": it, "num": num, "suf": suf, "cls": "instrument", "parent": t,
                                     "desc": f"{desc} {suf} {IWORD[it]}".replace("  ", " "), "id": f"tag/{fac}{sys_}{it}{num}{suf}",
                                     "syncs": set(SYNCS)})
        for w in range(1, 7 if fac == "OSB" else 4):
            wells.append({"id": f"well/{fac}-{w:02d}", "fac": fac, "name": f"{fac}-{w:02d}", "uwi": f"42-501-{R.randrange(10000, 99999)}",
                          "oil": R.randrange(300, 4000), "syncs": set(SYNCS)})
    T = {t["id"]: t for t in tags}
    E = {e["id"]: e for e in equipment}
    for e in equipment:
        e["jde_serial"] = R.random() < 0.5             # JDE has the serial for about half its assets

    # the stories
    spare = {"id": "eq/OSB-spare-pump", "equnr": str(next(equnr)), "serial": serial(), "tag": None, "mfr": "Sulzer",
             "mfr_maximo": "SULZER PUMPS", "model": "MSD-D 4x6x11", "cls": "pump", "desc": "oil export pump spare", "fac": "OSB",
             "installed": None, "cost": 410000, "syncs": set(SYNCS), "jde_serial": False}
    equipment.append(spare)
    failed = E["eq/OSB20P2001A"]                      # fails in 03; the spare takes its place, it goes to the warehouse
    swap_date = "2026-10-02"
    copied = E["eq/OSB20P2001B"]                      # Maximo carries pump A's serial on pump B's asset until 04
    renumbered = T["tag/KES62E6201"]                  # SAP renumbers it to ...E6201A in 02; Maximo and the P&ID catch up in 04
    # decommissioned in 03: the tags stay in SAP and Maximo with a status (work orders and old logs still point at
    # them), the drum leaves its tag, the P&ID revision drops them and their lines
    gone = [T["tag/KES43V4301"], T["tag/KES43LT4301"]]
    gone_eq = E["eq/KES43V4301"]
    decom = "2026-10-05"
    for t in gone:
        t["decom"] = "03-next-month"
    gone_eq["decom"] = decom
    # a test location someone made in Maximo and deleted a month later: the one thing that really vanishes
    test_loc = {"fac": "OSB", "sys": "99", "typ": "TEST", "num": "1", "suf": "", "cls": "test", "desc": "test location do not use",
                "id": "tag/OSB99TEST1", "syncs": {"01-first", "02-next-week"}, "maximo_only": True}
    tags.append(test_loc)
    pi_only = {"fac": "OSB", "sys": "20", "typ": "TT", "num": "2099", "suf": "", "cls": "instrument", "parent": T["tag/OSB20P2001A"],
               "desc": "oil export pump bearing temperature", "id": "tag/OSB20TT2099", "syncs": set(SYNCS), "pi_only": True}
    tags.append(pi_only)
    T[pi_only["id"]] = pi_only

    def tkey(t, sync, src):
        if t is renumbered and (src == "sap" and sync != "01-first" or src in ("maximo", "pid") and sync == "04-fixes"):
            return dict(t, suf="A")
        return t

    jde_no = iter(range(880200, 889999, 13))
    jde = {e["id"]: str(next(jde_no)) for e in equipment}
    asset_no = iter(range(77100, 79999, 11))
    maximo_asset = {e["id"]: f"A-{next(asset_no)}" for e in equipment}
    wo_no = iter(range(1504000, 1599999, 17))

    # work orders and log entries, appearing over time
    wos = []
    for e in equipment:
        if e["tag"] is None:
            continue
        for k in range(R.randrange(1, 4)):
            when = f"2026-0{R.randrange(6, 10)}-{R.randrange(10, 28)}"
            sync = SYNCS[0] if when < "2026-09-14" else SYNCS[1]
            wos.append({"no": f"WO{next(wo_no)}", "eq": e, "type": "PM", "date": when, "from": sync,
                        "name": f"PM {e['desc']} {['3M inspection', '6M lube', 'vibration survey'][k % 3]}"})
    wos.append({"no": f"WO{next(wo_no)}", "eq": failed, "type": "CM", "date": "2026-10-01", "from": "03-next-month",
                "name": "CM oil export pump A seal failure, pump tripped", "failure": "SEAL-LEAK"})
    wos.append({"no": f"WO{next(wo_no)}", "eq": spare, "type": "CM", "date": swap_date, "from": "03-next-month",
                "name": "CM install spare pump at 20-P-2001A"})

    # operator logs and what the NER found in them: (facility, text, [(surface, how, truth thing)])
    logs = []

    def mention_of_tag(t, style):
        surface = {"tag": f"{t['sys']}-{t['typ']}-{t['num']}{t['suf']}", "desc": t["desc"],
                   "typo": t["desc"].replace("export", "exprot").replace("compressor", "compresor").replace("pump", "pmp")}[style]
        return (surface, "tag" if style == "tag" else "desc", t["id"])

    eq_tags = [t for t in tags if t["cls"] not in ("instrument", "test") and t not in gone]
    for i in range(60):
        t = eq_tags[R.randrange(len(eq_tags))]
        fac = t["fac"]
        style = ["tag", "desc", "tag", "typo"][i % 4]
        ments = [mention_of_tag(t, style)]
        text = f"{ments[0][0]} " + R.choice(["tripped on high vibration, restarted", "running rough, monitoring",
                                              "isolated for maintenance", "back in service", "alarm cleared"])
        if i % 5 == 0:
            w = R.choice([w for w in wells if w["fac"] == fac])
            ments.append((w["name"], "well", w["id"]))
            text += f"; {w['name']} choke opened to 40%"
        if i % 9 == 0:
            ments.append(("crane", "desc", f"nil/{fac}-crane"))            # nothing in the register: a NIL link
            text += "; crane lift postponed for wind"
        date = f"2026-{'09' if i < 30 else '10'}-{(i % 27) + 1:02d}"
        sync = SYNCS[0] if i < 25 else SYNCS[1] if i < 40 else SYNCS[2]
        logs.append({"key": f"{fac}-{date}-{i:03d}", "fac": fac, "text": text, "ments": ments, "date": date, "from": sync})
    logs.append({"key": "OSB-2026-10-01-900", "fac": "OSB", "date": "2026-10-01", "from": "03-next-month",
                 "text": "oil export pump A seal leak, pump tripped, swapped to B", "ments": [
                     ("oil export pump A", "desc", "tag/OSB20P2001A"), ("20-P-2001B", "tag", "tag/OSB20P2001B")]})

    for si, sync in enumerate(SYNCS):
        for src in ("sap", "maximo", "jde", "pi", "pid", "ec", "ner"):
            ds.touch(sync, src)
        # facilities, systems, warehouses (SAP functional locations)
        for fac, fname in FACILITIES.items():
            ds.record(sync, "sap", f"fac/{fac}", {"key": f"FL/{fac}", "kind": "facility", "name": fname,
                                                  "identifiers": {"tag_key": fac}, "attributes": {"country": "US", "operator": "Example Energy"}})
            ds.record(sync, "sap", f"store/{fac}", {"key": f"FL/{fac}-WH", "kind": "store", "name": f"{fname} warehouse",
                                                    "identifiers": {"tag_key": f"{fac}WH"}})
            ds.relation(sync, "sap", {"type": "part_of", "from": f"sap:FL/{fac}-WH", "to": f"sap:FL/{fac}"}, f"store/{fac}", f"fac/{fac}")
            for sys_, (sname, _) in SYSTEMS.items():
                sid = f"sys/{fac}{sys_}"
                ds.record(sync, "sap", sid, {"key": f"FL/{fac}-{sys_}", "kind": "system", "name": f"{fname} {sname}",
                                             "identifiers": {"tag_key": f"{fac}-{sys_}"}})
                ds.relation(sync, "sap", {"type": "part_of", "from": f"sap:FL/{fac}-{sys_}", "to": f"sap:FL/{fac}"}, sid, f"fac/{fac}")
        # tags
        for t in tags:
            if sync not in t["syncs"]:
                continue
            fac = t["fac"]
            qdesc = f"{fac} {t['desc']}"
            off = bool(t.get("decom")) and si >= SYNCS.index(t["decom"])
            if not t.get("pi_only") and not t.get("maximo_only"):
                st = tkey(t, sync, "sap")
                key = f"FL/{tag_str(fac, st['sys'], st['typ'], st['num'], st['suf'], 'sap')}"
                prev = [f"FL/{tag_str(fac, t['sys'], t['typ'], t['num'], t['suf'], 'sap')}"] if st is not t else []
                ds.record(sync, "sap", t["id"], {"key": key, "kind": "tag", "name": t["desc"].capitalize(), "previous_keys": prev,
                                                 # a renumbered tag keeps its former key too, so old logs and late sources still link
                                                 "identifiers": {"tag_key": sorted({tag_str(fac, st["sys"], st["typ"], st["num"], st["suf"], "key"),
                                                                                    tag_str(fac, t["sys"], t["typ"], t["num"], t["suf"], "key")}),
                                                                 "description": qdesc},
                                                 "attributes": {"class": t["cls"], "criticality": "A" if t["typ"] in ("P", "K") else "C",
                                                                "facility": fac, "status": "decommissioned" if off else "active"}})
                parent = f"sap:FL/{tag_str(fac, t['parent']['sys'], t['parent']['typ'], t['parent']['num'], tkey(t['parent'], sync, 'sap')['suf'], 'sap')}" \
                    if t.get("parent") else f"sap:FL/{fac}-{t['sys']}"
                ds.relation(sync, "sap", {"type": "part_of", "from": f"sap:{key}", "to": parent}, t["id"],
                            t["parent"]["id"] if t.get("parent") else f"sys/{fac}{t['sys']}")
            if t["cls"] != "instrument":
                mt = tkey(t, sync, "maximo")
                mkey = tag_str(fac, mt["sys"], mt["typ"], mt["num"], mt["suf"], "maximo")
                ds.record(sync, "maximo", t["id"], {"key": f"LOC/{mkey}", "kind": "tag", "name": t["desc"].upper(),
                                                    "identifiers": {"tag_key": tag_str(fac, mt["sys"], mt["typ"], mt["num"], mt["suf"], "key")},
                                                    "attributes": {"criticality": "1" if t["typ"] in ("P", "K") else "3", "site": fac,
                                                                   "status": "DECOMMISSIONED" if off else "OPERATING"}})
            else:
                ptag = tag_str(fac, t["sys"], t["typ"], t["num"], t["suf"], "pi")
                ds.record(sync, "pi", t["id"], {"key": ptag, "kind": "tag", "name": ptag,
                                                "identifiers": {"tag_key": tag_str(fac, t["sys"], t["typ"], t["num"], t["suf"], "key")},
                                                "attributes": {"uom": UOM[t["typ"]][0 if fac == "OSB" else 1], "point_source": "OPC"}})
                if t.get("pi_only"):
                    ds.relation(sync, "pi", {"type": "part_of", "from": f"pi:{ptag}", "to": f"tag_key={fac}{t['parent']['sys']}{t['parent']['typ']}{t['parent']['num']}{t['parent']['suf']}"},
                                t["id"], t["parent"]["id"])
            # the P&ID reader: every tag on the drawing for its system (instruments too), and the drawing itself
            if not t.get("pi_only") and not t.get("maximo_only") and not off:
                pt = tkey(t, sync, "pid")
                ptxt = tag_str(fac, pt["sys"], pt["typ"], pt["num"], pt["suf"], "pid")
                dwg = f"{fac}-PID-{t['sys']}-001"
                ds.record(sync, "pid", t["id"], {"key": f"{dwg}/{ptxt}", "kind": "tag", "name": ptxt,
                                                 "identifiers": {"tag_key": tag_str(fac, pt["sys"], pt["typ"], pt["num"], pt["suf"], "key")}})
                ds.relation(sync, "pid", {"type": "shown_on", "from": f"pid:{dwg}/{ptxt}", "to": f"pid:{dwg}"}, t["id"], f"dwg/{dwg}")
                # the P&ID reader hangs pump B's pressure transmitter on pump A as well (a leader line read to the
                # wrong pump): two parents in the physical hierarchy, until the reader is fixed
                if t["id"] == "tag/OSB20PT2001B" and sync != "04-fixes":
                    ds.relation(sync, "pid", {"type": "part_of", "from": f"pid:{dwg}/{ptxt}", "to": "tag_key=OSB20P2001A"},
                                t["id"], "tag/OSB20P2001A")
        for fac in FACILITIES:
            for sys_, (sname, _) in SYSTEMS.items():
                dwg = f"{fac}-PID-{sys_}-001"
                ds.record(sync, "pid", f"dwg/{dwg}", {"key": dwg, "kind": "document", "name": f"P&ID {FACILITIES[fac]} {sname}",
                                                      "identifiers": {"document": dwg}, "attributes": {"revision": "C" if sync == "04-fixes" else "B"}})
                for a, b in FLOWS[sys_]:
                    ta, tb = T[f"tag/{fac}{a if a[0].isdigit() else sys_ + a}"], T[f"tag/{fac}{b if b[0].isdigit() else sys_ + b}"]
                    if any(x.get("decom") and si >= SYNCS.index(x["decom"]) for x in (ta, tb)):
                        continue
                    ka, kb = (tag_str(fac, x["sys"], x["typ"], x["num"], tkey(x, sync, "pid")["suf"], "key") for x in (ta, tb))
                    ds.relation(sync, "pid", {"type": "flows_to", "from": f"tag_key={ka}", "to": f"tag_key={kb}", "attributes": {"drawing": dwg}},
                                ta["id"], tb["id"])
        # equipment, installed at tags
        swapped = si >= SYNCS.index("03-next-month")
        for e in equipment:
            if sync not in e["syncs"]:
                continue
            fac = e["fac"]
            ds.record(sync, "sap", e["id"], {"key": f"EQ/{e['equnr']}", "kind": "equipment", "name": e["desc"].capitalize(),
                                             "identifiers": {"serial": e["serial"], "sap_equnr": e["equnr"], "description": f"{fac} {e['desc']}"},
                                             "attributes": {"manufacturer": e["mfr"], "model": e["model"], "class": e["cls"],
                                                            "status": "scrapped" if e.get("decom") and swapped else
                                                            "installed" if (e["tag"] and not (e is failed and swapped)) or (e is spare and swapped) else "in stock"}})
            mser = failed["serial"] if e is copied and sync != "04-fixes" else e["serial"]
            ids = {"serial": mser}
            if e["cls"] != "vessel":                  # Maximo has the SAP number for most assets
                ids["sap_equnr"] = e["equnr"]
            ds.record(sync, "maximo", e["id"], {"key": maximo_asset[e["id"]], "kind": "equipment", "name": e["desc"].upper(),
                                                "identifiers": ids, "attributes": {"manufacturer": e["mfr_maximo"], "model": e["model"]}})
            jids = {"description": f"{fac} {e['desc'].upper().replace('EXPORT', 'EXP')}"}
            if e["jde_serial"] or e is spare:
                jids = {**jids, "serial": e["serial"]} if e is not spare else {"description": f"{fac} SPARE PUMP OIL EXP"}
            ds.record(sync, "jde", e["id"], {"key": jde[e["id"]], "kind": "equipment", "name": f"{fac} {e['desc'].upper()}",
                                             "identifiers": jids, "attributes": {"cost_usd": e["cost"], "business_unit": fac}})
            # where it's installed, from SAP and from Maximo, dated
            spans = []
            if e["tag"] is not None:
                end = swap_date if e is failed and swapped else decom if e.get("decom") and swapped else None
                spans.append((e["tag"], e["installed"], end))
            if e is spare and swapped:
                spans.append((failed["tag"], swap_date, None))
            for t, frm, to in spans:
                if sync not in t["syncs"]:
                    continue
                st = tkey(t, sync, "sap")
                ds.relation(sync, "sap", {"type": "installed_at", "from": f"sap:EQ/{e['equnr']}",
                                          "to": f"sap:FL/{tag_str(fac, st['sys'], st['typ'], st['num'], st['suf'], 'sap')}",
                                          "valid_from": frm, "valid_to": to}, e["id"], t["id"])
                mt = tkey(t, sync, "maximo")
                ds.relation(sync, "maximo", {"type": "installed_at", "from": f"maximo:{maximo_asset[e['id']]}",
                                             "to": f"maximo:LOC/{tag_str(fac, mt['sys'], mt['typ'], mt['num'], mt['suf'], 'maximo')}",
                                             "valid_from": frm, "valid_to": to}, e["id"], t["id"])
            if e is spare and not swapped or e is failed and swapped:
                ds.relation(sync, "sap", {"type": "stored_at", "from": f"sap:EQ/{e['equnr']}", "to": f"sap:FL/{fac}-WH",
                                          "valid_from": swap_date if e is failed else "2025-02-01"}, e["id"], f"store/{fac}")
        # wells
        for w in wells:
            ds.record(sync, "sap", w["id"], {"key": f"FL/{w['name']}", "kind": "well", "name": w["name"],
                                             "identifiers": {"well_key": w["uwi"], "well_name": w["name"]}})
            ds.relation(sync, "sap", {"type": "part_of", "from": f"sap:FL/{w['name']}", "to": f"sap:FL/{w['fac']}"}, w["id"], f"fac/{w['fac']}")
            ds.record(sync, "ec", w["id"], {"key": f"W{w['uwi'].replace('-', '')}", "kind": "well", "name": f"{FACILITIES[w['fac']]} {w['name'][-2:]}",
                                            "identifiers": {"well_key": w["uwi"].replace("-", ""), "well_name": w["name"]},
                                            "attributes": {"status": "producing", "lift": "gas lift"}})
            ds.relation(sync, "ec", {"type": "flows_to", "from": f"well_key={w['uwi']}", "to": f"tag_key={w['fac']}10M1001"},
                        w["id"], f"tag/{w['fac']}10M1001")
        # operator logs stay in the log system: the NER's mentions in them come here, to be linked
        for lg in logs:
            if si < SYNCS.index(lg["from"]):
                continue
            for j, (surface, how, thing) in enumerate(lg["ments"]):
                mkey = f"{lg['key']}#{j}"
                if how == "tag":
                    ids = {"tag_key": lg["fac"] + surface.replace("-", "")}
                elif how == "well":
                    ids = {"well_name": surface}
                else:
                    ids = {"description": f"{lg['fac']} {surface}"}
                ds.record(sync, "ner", thing, {"key": mkey, "name": surface, "identifiers": ids,
                                               "attributes": {"label": "WELL" if how == "well" else "EQUIPMENT", "log_entry": lg["key"],
                                                              "confidence": 0.97 if how != "desc" else 0.71}})
    # what stays outside: work orders in Maximo, time series in PI, the log entries themselves. Each holds a
    # reference that must name the right thing once Lattice has resolved everything.
    for wo in wos:
        e = wo["eq"]
        ds.external("maximo_work_orders", f"maximo:{maximo_asset[e['id']]}", e["id"], work_order=wo["no"], type=wo["type"], date=wo["date"])
        if e["tag"] is not None:
            ds.external("maximo_work_orders", f"tag_key={tag_str(e['fac'], e['tag']['sys'], e['tag']['typ'], e['tag']['num'], e['tag']['suf'], 'key')}",
                        e["tag"]["id"], work_order=wo["no"])
    for t in tags:
        if t["cls"] == "instrument":
            ds.external("pi_series", f"tag_key={tag_str(t['fac'], t['sys'], t['typ'], t['num'], t['suf'], 'key')}", t["id"],
                        point=tag_str(t["fac"], t["sys"], t["typ"], t["num"], t["suf"], "pi"))
    for lg in logs:
        for j, (surface, how, thing) in enumerate(lg["ments"]):
            ds.external("operator_logs", f"ner:{lg['key']}#{j}", thing, entry=lg["key"], text=lg["text"])
    ds.write(os.path.join(HERE, "data"))


if __name__ == "__main__":
    main()
