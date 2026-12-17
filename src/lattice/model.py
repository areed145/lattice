"""The model: things, links and rules, kept as YAML.

The live copy is <data_dir>/model.yaml, edited from the UI. On first start it's seeded from <data_dir>/seed/model.yaml
when there is one, so a deploy can ship a model kept in Git. GET /api/model.yaml returns the live copy, for anything
that wants to copy it back into Git.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading

import yaml

DATA = os.environ.get("LATTICE_DATA_DIR", os.environ.get("DATA_DIR", "/var/lib/lattice"))
LIVE = os.path.join(DATA, "model.yaml")
SEED = os.path.join(DATA, "seed", "model.yaml")
SITES = ["home"]           # the configured sites (configure()); "shared" is always allowed too
_lock = threading.Lock()


def configure(data_dir: str, sites) -> None:
    global DATA, LIVE, SEED, SITES
    DATA = data_dir
    LIVE = os.path.join(DATA, "model.yaml")
    SEED = os.path.join(DATA, "seed", "model.yaml")
    SITES = list(sites)

HEADER = """\
# Lattice model: which HA devices, Proxmox guests and hand-made nodes are one thing, and how things connect.
# Edited from the Lattice UI; GET /api/model.yaml returns the live copy. See docs/model.md.
#
# References: a thing id ("nuc"), "@Name" / "@integration:Name" (an HA device by name), "ha:<device_id>" (by
# registry id: survives renames, what the UI writes), "proxmox:<host>" (a Proxmox node or guest). Those mean the
# default site's; another site's are "@cabin:Name", "ha:cabin:<device_id>" and "proxmox:cabin:<host>". A name that one
# HA device has is rewritten to its "ha:" id on the next run; a name several devices share stays a name. A device
# that joins a thing because the names match (or two devices that share a name) is written in by id at that point,
# as a member (or an alias), so renaming either side later keeps the join; "split" in the UI undoes it.
#   sites:       {site: {label, ha}}  per site: what to call it, and the thing its HA is (where its HA services and
#                unconnected devices hang)
#   things:      [{id, label, area, kind, site, members: [refs beyond the HA devices named like it]}]
#                site: one of the configured sites (default: the default site), or shared (in no one site: a
#                tailnet, the internet, cloud services)
#   links:       [device, what it connects up to, connection]
#   observers:   integrations that watch a host rather than being how it connects (Ping)
#   integrations: {integration: [parent, connection]}    devices: {ref: [parent, connection] or [null, null]}
#                "cabin:ecobee" is a rule for the cabin's ecobee devices only. A rule applies to a site's devices only
#                when its parent is in that site or shared, so "ecobee: [home_router, wi-fi]" leaves other sites alone.
#   via_conn:    {integration: what HA's "connected via" means for it}
#   services:    {parent, conn, runs_on: [...], cloud: [...]}
#   entities:    {entity_id: ref}  an HA entity on no device (a YAML template or ping sensor) attached to a thing
#   hide_integrations: [integration]  not things at all (the add-on marketplace lists software as devices)
#   topology:    {ref: {x, y, w, h, status}}  its box on Grafana's Topology page (% of the panel) and the HA sensor
#                that colors it (entity id without the domain, e.g. status_proxmox: text up / down)
#   overrides:   {ref: {name, kind, area, site}}  what a thing is called and is, when not what HA or Proxmox says
#   aliases:     [[ref, ref]]  accepted suggestions: one thing       not_aliases: [[ref, ref]]  rejected: never one thing
"""
KEYS = ["sites", "things", "overrides", "entities", "topology", "links", "observers", "integrations", "devices", "via_conn", "services", "hide_models", "hide_integrations", "aliases", "not_aliases"]
KINDS = ["infrastructure", "hub", "device", "service"]
REF = re.compile(r"^(@.+|ha:(\w+:)?[\w-]+|proxmox:(\w+:)?[\w.-]+|[a-z][\w-]*)$")


def _sites() -> list[str]:
    return [*SITES, "shared"]


def validate(m: dict) -> list[str]:
    errs = []
    if not isinstance(m, dict):
        return ["the model must be a mapping"]
    for k in m:
        if k not in KEYS:
            errs.append(f"unknown key {k}")
    ids = set()
    for t in m.get("things") or []:
        if not isinstance(t, dict) or not re.fullmatch(r"[a-z][\w-]*", str(t.get("id", ""))):
            errs.append(f"thing needs an id of letters, digits, - or _: {t!r}")
            continue
        if t.get("site") and t["site"] not in _sites():
            errs.append(f"things.{t['id']}.site: one of {', '.join(_sites())}")
        if t["id"] in ids:
            errs.append(f"thing {t['id']} twice")
        ids.add(t["id"])
        for r in t.get("members") or []:
            if not REF.match(str(r)):
                errs.append(f"things.{t['id']}: bad reference {r!r}")
    for name in ("links",):
        for l in m.get(name) or []:
            if not (isinstance(l, list) and len(l) == 3 and all(isinstance(x, str) for x in l)):
                errs.append(f"{name}: each is [from, to, connection]: {l!r}")
    ov = m.get("overrides") or {}
    if not isinstance(ov, dict) or not all(REF.match(str(k)) and isinstance(v, dict) and set(v) <= {"name", "kind", "area", "site"} for k, v in ov.items()):
        errs.append("overrides: each is ref: {name, kind, area, site}")
    for k, v in ov.items() if isinstance(ov, dict) else []:
        if isinstance(v, dict) and v.get("kind") and v["kind"] not in KINDS:
            errs.append(f"overrides.{k}.kind: one of {', '.join(KINDS)}")
        if isinstance(v, dict) and v.get("site") and v["site"] not in _sites():
            errs.append(f"overrides.{k}.site: one of {', '.join(_sites())}")
    st = m.get("sites") or {}
    if not isinstance(st, dict) or not all(k in SITES and isinstance(v, dict) and set(v) <= {"label", "ha"} for k, v in st.items()):
        errs.append(f"sites: each is one of {', '.join(SITES)}: {{label, ha}}")
    for name in ("aliases", "not_aliases"):
        for p in m.get(name) or []:
            if not (isinstance(p, list) and len(p) == 2 and all(REF.match(str(x)) for x in p)):
                errs.append(f"{name}: each is [ref, ref]: {p!r}")
    return errs


def load() -> dict:
    with _lock:
        if not os.path.exists(LIVE):
            os.makedirs(DATA, exist_ok=True)
            if os.path.exists(SEED):
                shutil.copy(SEED, LIVE)
            else:
                return {k: [] for k in ("things", "links")}
        with open(LIVE) as f:
            return yaml.safe_load(f) or {}


def _dump(m: dict) -> str:
    # one link or alias per line: the file stays readable and git diffs stay small
    class D(yaml.SafeDumper):
        pass

    def seq(dumper, data):
        flow = len(data) <= 4 and all(isinstance(x, (str, type(None))) for x in data)
        return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=flow)
    D.add_representer(list, seq)
    body = yaml.dump({k: m[k] for k in KEYS if k in m}, Dumper=D, sort_keys=False, allow_unicode=True, width=140)
    return HEADER + "\n" + body


def pin(m: dict, pins: dict, adopt: dict | None = None) -> bool:
    """make the model say by device id what it now says by name, in place -> changed?
    pins (from resolve): "@Name" references -> the "ha:<id>" each names now. Where a key exists twice after that (a
    rule by name and one by id for the same device), the first one stays: that is the one the resolver used.
    adopt (from resolve): joins made by name this run (a device named like a model thing; two devices with one name),
    written as members and aliases, so renaming the thing or either device later can't undo them. "Different"
    (not_aliases, the UI's "split") still undoes them on purpose."""
    adopt = adopt or {}
    if not pins and not adopt.get("members") and not adopt.get("aliases"):
        return False
    before = _dump(m)
    for t in m.get("things") or []:
        new = adopt.get("members", {}).get(t["id"]) or []
        if new:
            t["members"] = list(dict.fromkeys([*(t.get("members") or []), *new]))
    al = m.get("aliases") or []
    for a, b in adopt.get("aliases") or []:
        if not any(sorted(x) == sorted([a, b]) for x in al):
            al.append([a, b])
    if al:
        m["aliases"] = al
    p = lambda r: pins.get(r, r) if isinstance(r, str) else r
    for t in m.get("things") or []:
        if t.get("members"):
            t["members"] = list(dict.fromkeys(p(r) for r in t["members"]))
    for name in ("links", "aliases", "not_aliases"):
        if m.get(name):
            m[name] = [[p(x) for x in l[:2]] + list(l[2:]) for l in m[name]]
    for name in ("devices", "topology", "overrides"):
        d = m.get(name)
        if isinstance(d, dict):
            new = {}
            for k, v in d.items():
                new.setdefault(p(k), v)
            m[name] = new
    for name in ("integrations", "devices"):
        for k, v in (m.get(name) or {}).items():
            if isinstance(v, list) and v:
                v[0] = p(v[0])
    if isinstance(m.get("entities"), dict):
        m["entities"] = {k: p(v) for k, v in m["entities"].items()}
    if isinstance(m.get("services"), dict) and "parent" in m["services"]:
        m["services"]["parent"] = p(m["services"]["parent"])
    return _dump(m) != before


def save(m: dict) -> None:
    errs = validate(m)
    if errs:
        raise ValueError("; ".join(errs))
    text = _dump(m)
    with _lock:
        os.makedirs(DATA, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=DATA, prefix=".model-")
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, LIVE)


def text() -> str:
    with _lock:
        with open(LIVE) as f:
            return f.read()
