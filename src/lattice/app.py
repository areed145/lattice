"""Lattice: resolves HA devices, Proxmox guests and hand-made nodes into things and connections, suggests aliases,
and publishes the result to InfluxDB (and as JSON for anything else).

Every refresh_seconds (and after each edit): read each site's HA registries and Proxmox guests, resolve, publish.
"""
from __future__ import annotations

import html
import json
import logging
import os
import threading
import time
import traceback

import uvicorn
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import __version__, config, model, publish, sources
from . import resolve as R
from .resolve import resolve
from .console import print_banner
from .suggest import suggest

log = logging.getLogger("lattice")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
CFG = config.load()
R.configure(CFG.default_site, CFG.site_keys)
model.configure(CFG.data_dir, CFG.site_keys)
STATE = os.path.join(CFG.data_dir, "state.json")
HERE = os.path.dirname(os.path.abspath(__file__))


class Service:
    def __init__(self):
        self.lock = threading.RLock()
        self.raw = {}               # last good HA registries, by house
        self.guests = {}            # last good Proxmox guests, by house
        self.devices = []
        self.loose = []
        self.graph = {"things": [], "edges": [], "unresolved": [], "renamed": []}
        self.suggestions = []
        self.status = {"published": "not yet" if CFG.influx.bucket else "off: no influxdb.bucket in the config", "last_run": None,
                       "sites": {k: {"ha": "not read yet", "proxmox": "not read yet" if s.proxmox_bucket else "off"} for k, s in CFG.sites.items()}}
        try:
            with open(STATE) as f:
                st = json.load(f)
        except (OSError, ValueError):
            st = {}
        self.ledger, self.memory = st.get("ledger", {}), st.get("memory", {})

    def save_state(self):
        os.makedirs(CFG.data_dir, exist_ok=True)
        tmp = STATE + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"ledger": self.ledger, "memory": self.memory}, f)
        os.replace(tmp, STATE)

    def collect(self):
        """read the sources; a source that fails keeps its last good data (and says so in status.sites)"""
        for site, src in CFG.sites.items():
            st = self.status["sites"].setdefault(site, {})
            if not src.ha_url:
                st["ha"] = "off: no home_assistant.url"
            elif not src.ha_token:
                st["ha"] = f"no {src.ha_token_env} in the environment yet"
            else:
                try:
                    raw = sources.ha_fetch(src.ha_url, src.ha_token)
                    self.ledger = sources.ledger_update(self.ledger, raw["entities"])
                    self.raw[site] = raw
                    st["ha"] = f"ok: {len(raw['devices'])} devices, {len(raw['entities'])} entities"
                except Exception as e:
                    st["ha"] = f"error: {e}"
                    log.warning("HA %s: %s", site, e)
            if not src.proxmox_bucket:
                continue
            if not (CFG.influx.url and CFG.influx.token):
                st["proxmox"] = f"no influxdb.url or {CFG.influx.token_env} yet"
                continue
            try:
                self.guests[site] = sources.proxmox_guests(CFG.influx, src.proxmox_bucket, site)
                st["proxmox"] = f"ok: {len(self.guests[site])} (node and guests)" if self.guests[site] else f"nothing in bucket {src.proxmox_bucket} yet"
            except Exception as e:
                st["proxmox"] = f"error: {e}"
                log.warning("Proxmox %s: %s", site, e)

    def rebuild(self, do_publish=True):
        with self.lock:
            m = model.load()
            self.devices = [d for site, raw in self.raw.items() for d in sources.ha_devices(raw, self.ledger, site)]
            self.loose = [e for site, raw in self.raw.items() for e in sources.loose_entities(raw, site)]
            guests = [g for gs in self.guests.values() for g in gs]
            floors = {site: sources.floors_by_area(raw) for site, raw in self.raw.items()}
            g = resolve(m, self.devices, guests, self.memory, self.loose if self.raw else None, floors)
            # names -> device ids, so a rename (in HA or here) can't break a reference or a join made by name
            if self.raw and model.pin(m, g.get("pins"), g.get("adopt")):
                model.save(m)
                log.info("model: pinned %s; members %s; aliases %s", g.get("pins"), g["adopt"]["members"], g["adopt"]["aliases"])
                g = resolve(m, self.devices, guests, self.memory, self.loose if self.raw else None, floors)
            g.pop("pins", None)
            g.pop("adopt", None)
            self.memory = g.pop("memory")
            self.graph = g
            self.suggestions = suggest(g["things"], {d.ref: d for d in self.devices}, m, edges=g["edges"])
            self.save_state()
            if do_publish and self.raw and CFG.influx.bucket and CFG.influx.token:
                try:
                    n = publish.write(CFG.influx, g)
                    self.status["published"] = f"ok: {n} rows at {time.strftime('%H:%M')}"
                except Exception as e:
                    self.status["published"] = f"error: {e}"
                    log.warning("publish: %s", e)
            self.status["last_run"] = int(time.time())

    def loop(self):
        while True:
            try:
                self.collect()
                self.rebuild()
            except Exception:
                log.error("run failed:\n%s", traceback.format_exc())
            time.sleep(CFG.refresh_seconds)


S = Service()


# ---------------------------------------------------------------- edits (each saves the model, re-resolves, publishes)
def edit(fn):
    with S.lock:
        m = model.load()
        fn(m)
        model.save(m)
        S.rebuild()


def _pairs(m, name):
    return m.setdefault(name, []) or m[name]


def _same(p, a, b):
    return sorted(p) == sorted([a, b])


def to_ref(x):
    """a thing id from the page -> the reference the model keeps: "d:<id>" -> "ha:<id>", "d:cabin:<id>" ->
    "ha:cabin:<id>", "pve:<host>" -> "proxmox:<host>"; a model thing's id stays itself"""
    if not isinstance(x, str):
        return x
    if x.startswith("d:"):
        return "ha:" + x[2:]
    if x.startswith("pve:"):
        return "proxmox:" + x[4:]
    return x


def dev_ref(device):
    """the device's model ref from what the page sends: its ref ("ha:cabin:<id>"), or a bare device id (the default site's)"""
    device = str(device or "")
    return device if device.startswith("ha:") else "ha:" + device


async def api_state(request):
    with S.lock:
        return JSONResponse({"config": CFG.public(), "version": __version__, "status": S.status, "things": S.graph["things"], "edges": S.graph["edges"],
                             "model_links": S.graph.get("model_links", []),
                             "loose": [e for e in S.loose if e["key"] not in (model.load().get("entities") or {})],
                             "unresolved": S.graph["unresolved"], "renamed": S.graph["renamed"],
                             "suggestions": S.suggestions, "model": model.load(),
                             "renames": renames()})


def renames():
    """entity ids renamed in HA (from the ledger): their history in InfluxDB is split between the ids"""
    out = []
    for row in S.ledger.values():
        ids = sorted(row["ids"].items(), key=lambda kv: kv[1][1])
        for old, (first, last) in ids[:-1]:
            out.append({"from": old, "to": ids[-1][0], "when": last})
    return sorted(out, key=lambda r: -r["when"])[:100]


async def api_graph(request):
    """the resolved graph, for anything that wants it"""
    with S.lock:
        return JSONResponse({"things": S.graph["things"], "edges": S.graph["edges"], "generated": S.status["last_run"]})


async def api_model_text(request):
    return PlainTextResponse(model.text(), media_type="text/yaml; charset=utf-8")


async def api_action(request):
    body = await request.json()
    act = body.get("action")
    a, b = body.get("a"), body.get("b")
    if act not in ("unlink", "link"):   # thing ids from the page -> references the model keeps (they survive renames)
        a, b = to_ref(a), to_ref(b)
    if act == "link":
        body["thing"], a, b = a, to_ref(a), to_ref(b)
    try:
        if act == "alias":            # a and b are one thing
            edit(lambda m: (_pairs(m, "aliases").append([a, b]),
                            m.__setitem__("not_aliases", [p for p in m.get("not_aliases") or [] if not _same(p, a, b)])))
        elif act == "not_alias":      # never one thing (also splits a same-name pair)
            edit(lambda m: (_pairs(m, "not_aliases").append([a, b]),
                            m.__setitem__("aliases", [p for p in m.get("aliases") or [] if not _same(p, a, b)])))
        elif act == "unreject":
            edit(lambda m: m.__setitem__("not_aliases", [p for p in m.get("not_aliases") or [] if not _same(p, a, b)]))
        elif act == "link":           # a connects up to b
            conn = (body.get("conn") or "").strip()
            if not (a and b and conn):
                raise ValueError("a link needs from, to and a connection")
            src = body.get("thing") or ""
            th = next((t for t in S.graph["things"] if t["id"] == src), None)
            devs = [mm for mm in (th or {}).get("members", []) if mm["source"] == "ha_device"]
            if devs and not any(x["id"] == src for x in model.load().get("things") or []):
                # an HA device: this replaces how it connects (HA's "connected via", its integration's rule)
                def put(m):
                    rules = m.setdefault("devices", {}) or {}
                    m["devices"] = rules
                    for mm in devs:
                        rules[mm["ref"]] = [b, conn]
                edit(put)
            else:                     # a thing from the model: one more link
                edit(lambda m: _pairs(m, "links").append([a, b, conn]))
        elif act == "unlink":         # a connection set here: a model link, or a device's own rule
            conn = body.get("conn")
            drop = {ml["i"] for ml in S.graph.get("model_links", []) if {ml["s"], ml["t"]} == {a, b} and ml["conn"] == conn}
            rules = {e["rule"] for e in S.graph["edges"] if e.get("rule") and {e["s"], e["t"]} == {a, b} and e["conn"] == conn}
            if not drop and not rules:
                raise ValueError("that connection comes from HA, not from here")
            def put(m):
                m["links"] = [l for i, l in enumerate(m.get("links") or []) if i not in drop]
                for k in rules:
                    (m.get("devices") or {}).pop(k, None)
            edit(put)
        elif act == "thing":          # add or change a hand-made thing
            t = body.get("thing") or {}
            def put(m):
                ts = _pairs(m, "things")
                old = next((x for x in ts if x["id"] == t.get("id")), None)
                new = {k: v for k, v in t.items() if k in ("id", "label", "area", "kind", "site", "members") and v not in (None, "", [])}
                if old:
                    old.clear()
                    old.update(new)
                else:
                    ts.append(new)
            edit(put)
        elif act == "edit":           # what a thing is called and is: name, type (kind), area. Empty: what HA says
            thing = body.get("thing") or ""
            want = {k: (body.get(k) or "").strip() for k in ("name", "kind", "area", "site")}
            def put(m):
                mt = next((x for x in m.get("things") or [] if x["id"] == thing), None)
                if mt:                    # a thing from the model: its own entry
                    if not want["name"]:
                        raise ValueError("a thing in the model needs a name")
                    th = next((t for t in S.graph["things"] if t["id"] == thing), None)
                    for mem in (th or {}).get("members", []):   # its entry wins: drop a member's older override
                        (m.get("overrides") or {}).pop(mem["ref"], None)
                    mt["label"] = want["name"]
                    for k in ("kind", "area", "site"):
                        if want[k]:
                            mt[k] = want[k]
                        else:
                            mt.pop(k, None)
                    return
                ov = m.get("overrides") or {}
                m["overrides"] = ov
                th = next((t for t in S.graph["things"] if t["id"] == thing), None)
                for mem in (th or {}).get("members", []):   # one entry per thing: drop a member's earlier one
                    ov.pop(mem["ref"], None)
                if th and want["name"] == th.get("auto_label"):
                    want["name"] = ""     # HA's own name: don't pin it, so a rename in HA still comes through
                if th and want["site"] == next((mm["site"] for mm in th["members"]), ""):
                    want["site"] = ""     # the site its source is in: nothing to say
                keep = {k: v for k, v in want.items() if v}
                if keep:
                    ov[to_ref(thing)] = keep
            edit(put)
        elif act in ("quiet", "unquiet"):   # an HA device with no connection of its own (a mount, a bridge entry)
            dev = body.get("device") or ""
            if not dev:
                raise ValueError("which device?")
            def put(m):
                rules = m.get("devices") or {}
                m["devices"] = rules
                if act == "quiet":
                    rules[dev_ref(dev)] = [None, None]
                elif rules.get(dev_ref(dev)) == [None, None]:
                    rules.pop(dev_ref(dev))
            edit(put)
        elif act == "observers":      # integrations that watch or mirror a thing rather than connect it (Ping, HomeKit)
            obs = [str(x).strip() for x in body.get("list") or [] if str(x).strip()]
            edit(lambda m: m.__setitem__("observers", obs))
        elif act == "attach":         # an entity on no HA device -> this thing
            eid = (body.get("entity") or "").strip()
            if not eid or "." not in eid:
                raise ValueError("pick an entity")
            ref = to_ref(body.get("thing") or "")
            def put(m):
                ents = m.get("entities") or {}
                m["entities"] = ents
                ents[eid] = ref
            edit(put)
        elif act == "detach":
            eid = body.get("entity") or ""
            edit(lambda m: (m.get("entities") or {}).pop(eid, None))
        elif act == "hide_integration":   # not things at all: HA's add-on marketplace lists software as devices
            integ = (body.get("integration") or "").strip()
            def put(m):
                hi = m.get("hide_integrations") or []
                if integ and integ not in hi:
                    hi.append(integ)
                m["hide_integrations"] = hi
            edit(put)
        elif act == "topo":           # its box on the Topology page (x, y, w, h in % of the panel) and status sensor
            box = body.get("box")
            thing = body.get("thing") or ""
            def put(m):
                topo = m.get("topology") or {}
                m["topology"] = topo
                th = next((t for t in S.graph["things"] if t["id"] == thing), None)
                for mem in (th or {}).get("members", []):
                    topo.pop(mem["ref"], None)
                ref = thing if any(x["id"] == thing for x in m.get("things") or []) else to_ref(thing)
                topo.pop(ref, None)
                if box:
                    clean = {k: round(float(box[k]), 1) for k in ("x", "y", "w", "h")}
                    if box.get("status"):
                        clean["status"] = str(box["status"]).split(".", 1)[-1]
                    topo[ref] = clean
            edit(put)
        elif act == "delete_thing":
            edit(lambda m: m.__setitem__("things", [x for x in m.get("things") or [] if x["id"] != a]))
        elif act == "refresh":
            S.collect()
            S.rebuild()
        else:
            return JSONResponse({"error": f"unknown action {act}"}, status_code=400)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    return await api_state(request)


async def healthz(request):
    return PlainTextResponse("ok")


async def index(request):
    # the script and styles with their file time in the URL: a deploy reaches the browser without a hard reload
    with open(os.path.join(HERE, "static", "index.html")) as f:
        page = f.read().replace("{{title}}", html.escape(CFG.ui.title))
    for name in ("map.js", "app.js", "app.css"):
        v = int(os.path.getmtime(os.path.join(HERE, "static", name)))
        page = page.replace(f"/static/{name}", f"/static/{name}?v={v}")
    return Response(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


class Guard(BaseHTTPMiddleware):
    """No login of its own (put it on a private network, or behind an access proxy), so: changes only from this page.
    A POST must carry X-Lattice: 1, which another site's page can't send without a CORS preflight this service never
    answers."""
    async def dispatch(self, request: Request, call_next):
        if request.method not in ("GET", "HEAD") and request.headers.get("x-lattice") != "1":
            return JSONResponse({"error": "missing X-Lattice header"}, status_code=403)
        resp = await call_next(request)
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self'; img-src 'self' data:"
        return resp


app = Starlette(routes=[
    Route("/", index), Route("/healthz", healthz),
    Route("/api/state", api_state), Route("/api/graph", api_graph), Route("/api/model.yaml", api_model_text),
    Route("/api/action", api_action, methods=["POST"]),
    Mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static"),
], middleware=[Middleware(Guard)])

def main():
    print_banner()
    model.load()                                  # seeds the live model from <data_dir>/seed on first start
    threading.Thread(target=S.loop, daemon=True).start()
    log.info("Lattice %s on :%s, sites %s", __version__, CFG.port, ", ".join(CFG.site_keys))
    uvicorn.run(app, host=os.environ.get("LATTICE_HOST", "0.0.0.0"), port=CFG.port, log_level="warning")


if __name__ == "__main__":
    main()
