"""Entity resolution: which HA devices, Proxmox guests and hand-made nodes are one real-world thing, and how things connect.

Pure: takes what the sources returned (sources.py) and the model (model.yaml), returns things and edges. No I/O, so
the tests can run it on fixtures.

References in the model name things in a few ways:
  "nuc"                 a thing from the model's things list
  "@Name"               the HA device with that name ("@integration:Name" where a name repeats)
  "ha:<device_id>"      an HA device by its registry id (what the UI writes: it survives a rename)
  "proxmox:<host>"      a Proxmox node or guest by the name Proxmox tags its metrics with

Sites: each place Lattice reads (a house, a cabin, an office) is a site. A reference without a site means the default
site (config default_site), so a one-site model never spells one out. Another site's references carry it:
"ha:cabin:<device_id>", "proxmox:cabin:<host>" and "@cabin:Name" (or "@cabin:integration:Name"). Things in no one
site (a tailnet, the internet, cloud services) have site "shared". Names only join things within one site: both
sites can have a "Living Room" and an Apple TV, and those aren't one thing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SOFT = {"runs on", "service", "integration", "cloud", "tailnet"}   # logical links, not wires or radios
SHARED = "shared"
DEFAULT = "home"           # the default site: a ref without a site means it (set from the config by configure())
SITES: tuple = (DEFAULT,)  # the configured sites


def configure(default: str, sites=()) -> None:
    """set the default site and the configured sites (app start-up; tests)"""
    global DEFAULT, SITES
    DEFAULT = default
    SITES = tuple(dict.fromkeys([default, *sites]))


def site_ref(kind: str, site: str, key: str) -> str:
    """("ha", "cabin", "abc") -> "ha:cabin:abc"; the default site's refs carry no site ("ha:abc")"""
    return f"{kind}:{key}" if site == DEFAULT else f"{kind}:{site}:{key}"


def site_key(site: str, entity_id: str) -> str:
    """("cabin", "sensor.x") -> "cabin:sensor.x": an entity's key across sites (each can have a sensor.x). The default
    site's is the bare entity id. The model's "entities" and er_member's ha_entity rows use it."""
    return entity_id if site in (DEFAULT, SHARED) else f"{site}:{entity_id}"


def split_name_ref(ref: str, sites=None) -> tuple[str, str]:
    """"@cabin:Name" -> ("cabin", "Name"); "@Name" and "@integration:Name" -> (the default site, ...)"""
    sites = SITES if sites is None else sites
    k = ref[1:]
    head = k.split(":", 1)[0]
    if ":" in k and head in sites and head != DEFAULT:
        return head, k.split(":", 1)[1]
    return DEFAULT, k


def short_name(name: str, device: str) -> str:
    """'NUC · Proxmox Client' -> 'Client': HA names an entity after its device (Ping's sometimes twice: "NUC · Proxmox
    NUC Proxmox round trip" -> 'Round trip')"""
    if device and name.lower().startswith(device.lower() + " "):
        rest = name[len(device) + 1:].strip()
        if not rest:
            return name
        again = _strip_loose(rest, device)
        return again if again is not None else rest[:1].upper() + rest[1:]
    loose = _strip_loose(name, device)
    return loose if loose is not None else name


def _strip_loose(name: str, device: str):
    # the same, compared loosely: "NUC Proxmox round trip" on NUC · Proxmox is "Round trip"; "NUC Proxmox" is the
    # device itself ("": display_name gives the thing's name)
    dw = re.findall(r"[a-z0-9]+", (device or "").lower())
    words = name.split()
    nw = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in words]
    if dw and [w for w in nw if w][:len(dw)] == dw:
        k = n = 0
        while n < len(dw):                   # skip the device's words (and bare punctuation like "·")
            if nw[k]:
                n += 1
            k += 1
        rest = " ".join(words[k:]).lstrip("-·:– ").strip()
        return rest[:1].upper() + rest[1:]
    return None


def display_name(thing: str, short: str) -> str:
    """What dashboards and the digest call an entity: its thing, then what it is ("Tempest · Temperature"); just the
    thing when the entity is named for it ("Front Door Lock" on Front Door Lock). One name everywhere, so it's clear
    what is meant: the thing's name is the entity service's (overrides included), not HA's device name."""
    short = (short or "").strip()
    if not short or key(short) == key(thing):
        return thing
    # Words compared loosely (case, punctuation): HA's names often repeat the thing's ("HVAC Upstairs cooling" on
    # HVAC · Upstairs, "Home Assistant down" on Home Assistant - Cabin). Words the name shares with the start of the
    # thing's drop off; a name made only of the thing's words ("Eero Office" on eero Pro 6 Office) is the thing.
    tw = [w for w in re.findall(r"[a-z0-9]+", thing.lower())]
    words = short.split()
    sw = [re.sub(r"[^a-z0-9]", "", w.lower()) for w in words]
    if all(w in tw for w in sw if w):
        return thing
    n = 0
    while n < len(sw) and n < len(tw) and sw[n] == tw[n]:
        n += 1
    if n:
        short = " ".join(words[n:]).lstrip("-·:– ").strip()
        short = short[:1].upper() + short[1:]
    return f"{thing} · {short}"


def key(s: str) -> str:
    """Names compared loosely: case, spaces and punctuation don't matter ("NUC · Proxmox" == "nuc proxmox"), nor the
    port HA's HomeKit bridge adds to an accessory's name ("Front Yard Camera:21068" == "Front Yard Camera")."""
    return re.sub(r"[^a-z0-9]+", "", re.sub(r":\d{2,5}$", "", (s or "").strip()).lower())


@dataclass
class Device:              # one HA device registry entry
    id: str
    name: str
    integration: str = ""
    manufacturer: str = ""
    model: str = ""
    area: str = ""
    floor: str = ""        # the floor its Area is on ("" for none)
    via: str = ""
    entry_type: str = ""
    created: float = 0.0
    macs: tuple = ()
    ips: tuple = ()
    entities: list = field(default_factory=list)      # [{"entity_id", "name", "former": [ids], "state"}]
    site: str = ""         # which site's HA it came from ("" -> the default site)

    def __post_init__(self):
        self.site = self.site or DEFAULT

    @property
    def ref(self):
        return site_ref("ha", self.site, self.id)


@dataclass
class Guest:               # a Proxmox node, guest or storage pool, as its metrics are tagged
    host: str
    type: str = ""         # node | qemu | lxc | storage
    vmid: str = ""
    site: str = ""         # which site's Proxmox wrote it ("" -> the default site)

    def __post_init__(self):
        self.site = self.site or DEFAULT

    @property
    def ref(self):
        return site_ref("proxmox", self.site, self.host)


class _Groups:
    """Union-find over refs, refusing any union that would put a not_aliases pair in one group."""

    def __init__(self, forbid):
        self.p, self.forbid = {}, [tuple(x) for x in forbid]

    def add(self, x):
        self.p.setdefault(x, x)

    def find(self, x):
        self.add(x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def members(self, x):
        r = self.find(x)
        return {y for y in self.p if self.find(y) == r}

    def union(self, a, b, force=False):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return True
        if not force:
            A, B = self.members(a), self.members(b)
            if any((x in A and y in B) or (x in B and y in A) for x, y in self.forbid):
                return False
        self.p[rb] = ra
        return True


def resolve(model: dict, devices: list[Device], guests: list[Guest], memory: dict | None = None, loose: list | None = None,
            floors: dict | None = None) -> dict:
    """-> {"things": [...], "edges": [...], "unresolved": [...], "memory": {ref: device_id}}

    memory: name refs ("@Name") resolved on earlier runs -> device id, so a rule written with a name keeps working
    after the device is renamed in HA (and is reported, so it can be rewritten).
    floors: {site: {area name: {"name", "level"}}} from each site's HA floor registry (sources.floors_by_area): a
    thing is on the floor its area is on in its own site, so an area set here in the UI gets its floor too.
    """
    memory = dict(memory or {})
    hide = set(model.get("hide_models") or [])
    hide_int = set(model.get("hide_integrations") or [])   # software listings, not devices (the add-on marketplace)
    devices = [d for d in devices if d.id and d.model not in hide and d.integration not in hide_int]
    by_ref = {d.ref: d for d in devices}
    by_id = {d.id: d for d in devices}
    by_gref = {g.ref: g for g in guests}
    sites = site_names(model, devices, guests)
    unresolved, renamed = [], []

    def find_dev(ref):
        """'@Name' / '@integration:Name' / '@cabin:Name' / 'ha:id' / 'ha:cabin:id' -> Device or None"""
        if ref.startswith("ha:"):
            return by_ref.get(ref)
        if not ref.startswith("@"):
            return None
        hit = _by_name(ref, devices, sites)
        hit = hit[0] if hit else None
        if hit:
            memory[ref] = hit.id
        elif ref in memory and memory[ref] in by_id:
            hit = by_id[memory[ref]]
            renamed.append({"ref": ref, "now": hit.name, "id": hit.id})
        return hit

    things = {t["id"]: t for t in model.get("things") or []}
    overrides = model.get("overrides") or {}

    def name_of(d):
        """the name a device goes by: one picked in the UI, else HA's. Same name, same thing, either way."""
        return (overrides.get(d.ref) or {}).get("name") or d.name

    def ref_key(ref):
        """a reference -> the union-find key it stands for (None when it names nothing)"""
        if ref in things:
            return "thing:" + ref
        if ref.startswith("proxmox:"):
            return ref if ref in by_gref else None
        d = find_dev(ref)
        return d.ref if d else None

    # "Different" pairs: refs -> the keys they stand for, so a pair written with a thing id or a name counts too
    G = _Groups([(ref_key(a), ref_key(b)) for a, b in model.get("not_aliases") or [] if ref_key(a) and ref_key(b)])
    adopt_members, adopt_aliases = {}, []   # joins made by name this run: pinned into the model by id (see adopt)
    for d in devices:
        G.add(d.ref)
    for g in guests:
        G.add(g.ref)
    for tid in things:
        G.add("thing:" + tid)

    def thing_site(t):
        return t.get("site") or DEFAULT

    # 1. the model's things take their listed members and every HA device named like them (in their own site; a
    # shared thing in either)
    for tid, t in things.items():
        for ref in t.get("members") or []:
            k = ref_key(ref)
            if k:
                G.union("thing:" + tid, k, force=True)
            else:
                unresolved.append({"where": f"things.{tid}.members", "ref": ref})
        for d in devices:
            if thing_site(t) not in (d.site, SHARED):
                continue
            if key(name_of(d)) == key(t.get("label", "")) or key(d.name) == key(t.get("label", "")):
                if G.find(d.ref) != G.find("thing:" + tid) and G.union("thing:" + tid, d.ref):
                    adopt_members.setdefault(tid, []).append(d.ref)   # written into the model: a rename can't undo it
    # 2. accepted aliases
    for a, b in model.get("aliases") or []:
        ka, kb = ref_key(a), ref_key(b)
        if ka and kb:
            G.union(ka, kb, force=True)
        else:
            unresolved.append({"where": "aliases", "ref": a if not ka else b})
    # 3. in HA the same name means the same thing (a host's Ping check and its own integration); so does the same
    # name picked in the UI (two things both named "Garage Camera" are one). Within one site only.
    first = {}
    for d in sorted(devices, key=lambda d: (d.created, d.id)):
        for k in dict.fromkeys(((d.site, key(d.name)), (d.site, key(name_of(d))))):
            if k in first:
                if G.find(first[k]) != G.find(d.ref) and G.union(first[k], d.ref):
                    adopt_aliases.append([first[k], d.ref])           # the same: an alias, so a rename can't undo it
            else:
                first[k] = d.ref

    # groups -> things
    groups = {}
    for x in list(G.p):
        groups.setdefault(G.find(x), set()).add(x)
    out, thing_of = {}, {}
    for refs in groups.values():
        model_ids = sorted(r[6:] for r in refs if r.startswith("thing:"))
        devs = sorted((by_ref[r] for r in refs if r.startswith("ha:")), key=lambda d: (d.created, d.id))
        gs = [by_gref[r] for r in refs if r.startswith("proxmox:")]
        if model_ids:
            tid = model_ids[0]
            t = things[tid]
            label, area, kind, site = t.get("label") or tid, t.get("area") or "", t.get("kind") or "", thing_site(t)
        elif devs:     # "d:<id>", "d:cabin:<id>": the ref of its oldest device with "d" for "ha"
            tid, label, area, kind, site = "d" + devs[0].ref[2:], devs[0].name, "", "", devs[0].site
        else:          # a Proxmox guest or pool nothing else knows: "pve:<host>", "pve:cabin:<host>"
            tid, label, area, kind, site = "pve" + gs[0].ref[7:], gs[0].host, "", "", gs[0].site
        topo_map = model.get("topology") or {}
        topo = next((topo_map[r[6:] if r.startswith("thing:") else r] for r in sorted(refs) if (r[6:] if r.startswith("thing:") else r) in topo_map), None)
        ov = next((overrides[r] for r in sorted(refs) if r in overrides), {})   # name, type, area set in the UI
        auto_label = label
        label, kind, area = ov.get("name") or label, ov.get("kind") or kind, ov.get("area") or area
        site = ov.get("site") or site
        th = {"id": tid, "label": label, "auto_label": auto_label, "topo": topo, "area": area, "kind": kind, "site": site, "model_thing": bool(model_ids),
              "devices": devs, "guests": gs}
        out[tid] = th
        for r in refs:
            thing_of[r] = tid

    def tref(ref):
        k = ref_key(ref) if ref else None
        return thing_of.get(k) if k else None

    # which HA devices add connections of their own: not those folded into a model thing (it has its own links), not
    # observers (Ping checks watch a host, they aren't how it connects)
    observers = set(model.get("observers") or [])
    quiet = {d.id for th in out.values() if th["model_thing"] for d in th["devices"]}
    quiet |= {d.id for d in devices if d.integration in observers}

    edges, seen, backbone = [], set(), set()

    def link(a, b, conn, why, rule=None):
        if not a or not b or a == b:
            return
        k = (min(a, b), max(a, b), conn)
        if k in seen:
            return
        seen.add(k)
        edges.append({"s": a, "t": b, "conn": conn, "why": why, **({"rule": rule} if rule else {})})

    model_links = []
    for i, l in enumerate(model.get("links") or []):
        a, b = tref(l[0]), tref(l[1])
        model_links.append({"i": i, "s": a, "t": b, "conn": l[2]})
        if not a or not b:
            unresolved.append({"where": "links", "ref": l[0] if not a else l[1]})
        link(a, b, l[2], "model link")
        backbone |= {x for x in (a, b) if x}
    def here(d, tid):
        """a rule written for one site (an integration's devices connect through one site's router) applies to a device
        only where the thing it points to is in the device's site, or shared"""
        return bool(tid) and out[tid]["site"] in (d.site, SHARED)

    rules = {}                     # device rules by device ref: a rule written with a name follows a rename
    for k, v in (model.get("devices") or {}).items():
        d = find_dev(k)
        if not d:
            unresolved.append({"where": "devices", "ref": k})
            continue
        if k.startswith("@"):      # a name rule: every device with that name (and integration, when given)
            with_integ = ":" in split_name_ref(k, sites)[1]     # d is what it names now, after a rename too
            same = [x for x in devices if x.site == d.site and key(x.name) == key(d.name) and (not with_integ or x.integration == d.integration)]
        else:
            same = [d]
        for x in same:
            rules.setdefault(x.ref, (k, v))
    integ_rules = model.get("integrations") or {}
    via_conn = model.get("via_conn") or {}
    svc = model.get("services") or {}
    runs_on, cloud = set(svc.get("runs_on") or []), set(svc.get("cloud") or [])
    site_cfg = model.get("sites") or {}
    svc_parents = {s: tref((site_cfg.get(s) or {}).get("ha") or (svc.get("parent") or "ha" if s == DEFAULT else "")) for s in sites}
    for d in devices:
        rk, rule = rules.get(d.ref, (None, None))
        if d.id in quiet and not (rule and rule[0]):   # a connection set here for it still counts
            continue
        svc_parent = svc_parents.get(d.site)          # that site's Home Assistant
        me = thing_of[d.ref]
        if rule:
            if rule[0]:
                link(me, tref(rule[0]), rule[1], "set here", rk)
            continue
        via = by_ref.get(site_ref("ha", d.site, d.via)) if d.via else None
        if via:
            link(me, thing_of[via.ref], via_conn.get(d.integration, "radio"), "HA: connected via")
            continue
        ir = integ_rules.get(f"{d.site}:{d.integration}") or integ_rules.get(d.integration)
        if ir and (here(d, tref(ir[0])) or (not tref(ir[0]) and d.site == DEFAULT)):
            link(me, tref(ir[0]), ir[1], "integration rule")
            continue
        if d.entry_type == "service" or d.integration in runs_on or d.integration in cloud:
            link(me, svc_parent, "runs on" if d.integration in runs_on else svc.get("conn") or "service", "HA service")
            if d.integration in cloud:
                link(me, tref("cloud"), "cloud", "cloud service")
            continue
        link(me, svc_parent, "integration", "HA integration")
    # Proxmox guests run on their site's node
    nodes = {}
    for g in guests:
        if g.type == "node":
            nodes.setdefault(g.site, thing_of[g.ref])
    for g in guests:
        if g.type in ("qemu", "lxc") and nodes.get(g.site):
            link(thing_of[g.ref], nodes[g.site], "runs on", "Proxmox guest")

    # entities on no HA device, attached to a thing by entity id (model "entities": {entity_id: ref}; another site's as
    # "cabin:sensor.x", since each site can have a sensor.x)
    by_eid = {e.get("key") or e["entity_id"]: e for e in loose or []}
    attached = {}
    for eid, ref in (model.get("entities") or {}).items():
        tid = tref(ref)
        if not tid:
            unresolved.append({"where": f"entities.{eid}", "ref": ref})
            continue
        e = by_eid.get(eid)
        if not e and loose is not None:
            unresolved.append({"where": "entities", "ref": eid})
            continue
        attached.setdefault(tid, []).append(e or {"entity_id": eid.split(":", 1)[-1], "key": eid, "name": eid, "state": None})

    # what each thing is, for colouring and the details card
    result = []
    for tid, th in out.items():
        devs, gs = th["devices"], th["guests"]
        ents = [e for d in devs for e in d.entities]
        n_ent = len(ents)
        n_un = sum(1 for e in ents if e.get("state") == "unavailable")
        with_model = next((d for d in devs if d.model), devs[0] if devs else None)
        is_service = bool(devs) and all(d.entry_type == "service" and d.integration not in integ_rules for d in devs) and not th["model_thing"]
        hub = any(e["t"] == tid and re.search(r"radio|built in", e["conn"]) for e in edges)
        machines = [g for g in gs if g.type != "storage"]
        kind = th["kind"] or ("infrastructure" if th["model_thing"] or tid in backbone or gs else
                              "hub" if hub else "service" if is_service else "device")
        up = next((e for e in edges if e["s"] == tid and e["conn"] not in SOFT), None) or next((e for e in edges if e["s"] == tid), None)
        area = th["area"] or next((d.area for d in devs if d.area), "")
        floor = ((floors or {}).get(th["site"]) or {}).get(area) or {}
        result.append({
            "id": tid, "label": th["label"], "auto_label": th["auto_label"], "topo": th["topo"], "site": th["site"],
            "area": area or "(no area)", "floor": floor.get("name") or "", "floor_level": floor.get("level"),
            "kind": kind,
            "conn": up["conn"] if up else ("infrastructure" if th["model_thing"] else "(none)"),
            "integration": " + ".join(dict.fromkeys(d.integration for d in devs)) or ("proxmox" if gs else "(not in HA)"),
            "manufacturer": with_model.manufacturer if with_model else "", "model": with_model.model if with_model else "",
            "status": "not in HA" if not devs else "online" if n_un == 0 else "offline" if n_un >= n_ent else "partial",
            "entities": n_ent, "unavailable": n_un,
            "degree": sum(1 for e in edges if tid in (e["s"], e["t"])),
            "pve": machines[0].host if machines else "",          # Proxmox node or guest: CPU, memory, traffic
            "storages": [g.host for g in gs if g.type == "storage"],   # Proxmox pools: disk use
            "members": [{"source": "ha_device", "key": d.id, "ref": d.ref, "site": d.site, "name": d.name, "integration": d.integration,
                         "manufacturer": d.manufacturer, "model": d.model, "area": d.area, "floor": d.floor} for d in devs]
                     + [{"source": "proxmox", "key": g.host, "ref": g.ref, "site": g.site, "name": g.host, "integration": "proxmox " + (g.type or ""),
                         "manufacturer": "", "model": f"vmid {g.vmid}" if g.vmid else "", "area": ""} for g in gs],
            # keyed by site_key ("sensor.x" at the default site, "cabin:sensor.x" at another): a shared thing (the internet) can hold
            # several sites' Ping checks, and one site's entity must never take another's name for having its id
            "entity_ids": sorted({site_key(d.site, i) for d in devs for e in d.entities for i in [e["entity_id"], *(e.get("former") or [])]}
                                 | {e.get("key") or e["entity_id"] for e in attached.get(tid, [])}),
            "entity_names": {**{site_key(d.site, e["entity_id"]): e.get("name") or e["entity_id"] for d in devs for e in d.entities},
                             **{e.get("key") or e["entity_id"]: e["name"] for e in attached.get(tid, [])}},
            # the preferred name of each entity (and of any id it had before a rename): see display_name
            "entity_display": {**{site_key(d.site, i): display_name(th["label"], short_name(e.get("name") or e["entity_id"], d.name))
                                  for d in devs for e in d.entities for i in [e["entity_id"], *(e.get("former") or [])]},
                               **{e.get("key") or e["entity_id"]: display_name(th["label"], e["name"]) for e in attached.get(tid, [])}},
            # each entity with its device, a short name (without the device's name in front) and its state now
            "entity_list": [{"entity_id": e["entity_id"], "device": d.id, "name": e.get("name") or e["entity_id"],
                             "short": short_name(e.get("name") or e["entity_id"], d.name),
                             "display": display_name(th["label"], short_name(e.get("name") or e["entity_id"], d.name)), "state": e.get("state"),
                             "former": e.get("former") or []} for d in devs for e in d.entities]
                         + [{"entity_id": e["entity_id"], "key": e.get("key") or e["entity_id"], "device": "", "name": e["name"], "short": e["name"],
                             "display": display_name(th["label"], e["name"]), "state": e.get("state"),
                             "former": []} for e in attached.get(tid, [])],
        })
    result.sort(key=lambda t: (t["kind"] != "infrastructure", key(t["label"])))
    return {"things": result, "edges": edges, "unresolved": unresolved, "renamed": renamed, "memory": memory,
            "model_links": model_links, "pins": pins(model, devices),
            "adopt": {"members": adopt_members, "aliases": adopt_aliases}}


def name_refs(model: dict) -> set[str]:
    """every "@Name" reference in the model"""
    refs = set()
    for t in model.get("things") or []:
        refs.update(t.get("members") or [])
    for l in model.get("links") or []:
        refs.update(l[:2])
    for name in ("aliases", "not_aliases"):
        for p in model.get(name) or []:
            refs.update(p)
    for name in ("devices", "topology", "overrides"):
        refs.update((model.get(name) or {}).keys())
    refs.update(v[0] for v in (model.get("integrations") or {}).values() if v and isinstance(v[0], str))
    refs.update(v[0] for v in (model.get("devices") or {}).values() if v and isinstance(v[0], str))
    refs.update(v for v in (model.get("entities") or {}).values() if isinstance(v, str))
    svc = model.get("services") or {}
    if isinstance(svc.get("parent"), str):
        refs.add(svc["parent"])
    return {r for r in refs if isinstance(r, str) and r.startswith("@")}


def site_names(model: dict, devices=(), guests=()) -> set[str]:
    """the sites: the configured ones, any the model lists under sites, and any a source says it came from"""
    return set(SITES) | set(model.get("sites") or {}) | {d.site for d in devices} | {g.site for g in guests}


def _by_name(ref: str, devices, sites) -> list[Device]:
    """'@Name' / '@integration:Name' / '@cabin:Name' / '@cabin:integration:Name' -> the devices it names, in its site
    (those of that integration when one is given and has any, else all with that name)"""
    site, k = split_name_ref(ref, sites)
    devices = [d for d in devices if d.site == site]
    hits = []
    if ":" in k:
        integ, nm = k.split(":", 1)
        hits = [d for d in devices if d.integration == integ and key(d.name) == key(nm)]
    return hits or [d for d in devices if key(d.name) == key(k)]


def pins(model: dict, devices: list[Device]) -> dict[str, str]:
    """"@Name" refs that name exactly one HA device now -> "ha:<device id>" ("ha:cabin:<device id>" at another site): a
    registry id survives a rename in HA, a name doesn't. A name more than one device has (a name rule meant for all of
    them) stays a name."""
    hide = set(model.get("hide_models") or [])
    hide_int = set(model.get("hide_integrations") or [])
    devices = [d for d in devices if d.id and d.model not in hide and d.integration not in hide_int]
    sites = site_names(model, devices)
    out = {}
    for ref in name_refs(model):
        hits = _by_name(ref, devices, sites)
        if len(hits) == 1:
            out[ref] = hits[0].ref
    return out
