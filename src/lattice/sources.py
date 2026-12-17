"""What the resolver works from: Home Assistant's registries (WebSocket API, read-only use of a dedicated user's
token), Proxmox nodes and guests (from the metrics Proxmox writes to InfluxDB), and the ledger of every entity id each
HA entity has had.

Only list/get commands are sent to HA: config/device_registry/list, config/entity_registry/list,
config/area_registry/list, config/floor_registry/list, config_entries/get and get_states. Nothing here changes HA.
"""
from __future__ import annotations

import json
import re
import time

import requests

from . import resolve as R
from .resolve import Device, Guest

VIA_SERVER = {"nut", "apcupsd", "mqtt", "zwave_js", "zha", "deconz", "esphome_dashboard"}
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def ha_fetch(url, token, timeout=20):
    """-> dict of the raw registry lists. Raises on any failure (the caller keeps the last good snapshot)."""
    import websocket   # websocket-client; imported here so the tests needn't have it

    if not url:
        raise RuntimeError("no Home Assistant URL configured")
    url = url.rstrip("/")
    ws = websocket.create_connection(re.sub(r"^http", "ws", url) + "/api/websocket", timeout=timeout)
    try:
        if json.loads(ws.recv()).get("type") != "auth_required":
            raise RuntimeError("HA didn't ask for auth")
        ws.send(json.dumps({"type": "auth", "access_token": token}))
        if json.loads(ws.recv()).get("type") != "auth_ok":
            raise RuntimeError("HA refused the token")
        out = {}
        for i, (name, cmd) in enumerate([("devices", "config/device_registry/list"), ("entities", "config/entity_registry/list"),
                                         ("areas", "config/area_registry/list"), ("floors", "config/floor_registry/list"),
                                         ("entries", "config_entries/get"), ("states", "get_states")], start=1):
            ws.send(json.dumps({"id": i, "type": cmd}))
            while True:
                msg = json.loads(ws.recv())
                if msg.get("id") == i:
                    break
            if not msg.get("success"):
                if name == "floors":      # an HA without floors (before 2024.4): no floors, everything else as before
                    out[name] = []
                    continue
                raise RuntimeError(f"{cmd}: {msg.get('error', {}).get('message', 'failed')}")
            out[name] = msg["result"]
        return out
    finally:
        ws.close()


def ledger_update(ledger: dict, entities: list, now=None) -> dict:
    """Every entity id each registry entry has had: {registry id: {"unique_id", "platform", "ids": {entity_id: [first, last]}}}.
    The registry id (and the integration's unique_id) stay the same when an entity id is renamed; InfluxDB doesn't:
    it starts a new series. This is what joins the two back up."""
    now = now or int(time.time())
    for e in entities:
        rid = e.get("id")
        if not rid:
            continue
        row = ledger.setdefault(rid, {"unique_id": e.get("unique_id"), "platform": e.get("platform"), "ids": {}})
        seen = row["ids"].setdefault(e["entity_id"], [now, now])
        seen[1] = now
    return ledger


def floors_by_area(raw: dict) -> dict[str, dict]:
    """{area name: {"name", "level"}}: the floor each HA Area is on (Settings -> Areas, labels & zones -> Floors).
    Areas on no floor are left out; level is HA's floor number (0 ground, 1 upstairs, -1 basement), None if unset."""
    floors = {f["floor_id"]: {"name": f.get("name") or f["floor_id"], "level": f.get("level")} for f in raw.get("floors") or []}
    return {a["name"]: floors[a["floor_id"]] for a in raw.get("areas") or [] if a.get("floor_id") in floors}


def ha_devices(raw: dict, ledger: dict, site: str = "") -> list[Device]:
    areas = {a["area_id"]: a["name"] for a in raw.get("areas") or []}
    on_floor = floors_by_area(raw)
    entries = {c["entry_id"]: c for c in raw.get("entries") or []}
    states = {s["entity_id"]: s for s in raw.get("states") or []}
    by_dev = {}
    for e in raw.get("entities") or []:
        if e.get("device_id") and not e.get("disabled_by"):
            by_dev.setdefault(e["device_id"], []).append(e)
    out = []
    for d in raw.get("devices") or []:
        if d.get("disabled_by"):
            continue
        ce = [entries[c] for c in d.get("config_entries") or [] if c in entries]
        ents, ips = [], set()
        for e in by_dev.get(d["id"], []):
            st = states.get(e["entity_id"], {})
            former = [x for x in (ledger.get(e.get("id"), {}).get("ids") or {}) if x != e["entity_id"]]
            ents.append({"entity_id": e["entity_id"], "name": (st.get("attributes") or {}).get("friendly_name") or e.get("name") or e.get("original_name") or e["entity_id"],
                         "state": st.get("state"), "former": former})
            if re.search(r"(^|_)ip(_address)?$", e["entity_id"].split(".", 1)[-1]) and IPV4.fullmatch(str(st.get("state", ""))):
                ips.add(st["state"])
        for c in ce:
            # an integration's address is the device's own, except where HA reaches the device through a server on
            # another machine (a UPS through the NUT server on pve): that address is the server's
            if c.get("domain") not in VIA_SERVER:
                ips |= set(IPV4.findall(c.get("title") or ""))
        ips = {ip for ip in ips if not ip.startswith(("127.", "0."))}
        created = d.get("created_at") or 0
        out.append(Device(
            id=d["id"], name=d.get("name_by_user") or d.get("name") or "(unnamed)",
            integration=ce[0]["domain"] if ce else "", manufacturer=d.get("manufacturer") or "", model=d.get("model") or "",
            area=areas.get(d.get("area_id"), ""), floor=on_floor.get(areas.get(d.get("area_id"), ""), {}).get("name", ""), via=d.get("via_device_id") or "", entry_type=d.get("entry_type") or "",
            created=float(created) if isinstance(created, (int, float)) else 0.0,
            macs=tuple(sorted(v.lower() for t, v in d.get("connections") or [] if t == "mac")), ips=tuple(sorted(ips)), entities=ents,
            site=site))
    return out


SKIP_DOMAINS = {"automation", "script", "zone", "person", "sun", "scene", "update", "conversation", "tts", "stt", "todo",
                "event", "weather", "input_boolean", "input_number", "input_select", "input_text", "input_datetime", "input_button",
                "button", "timer", "counter", "schedule", "calendar", "image", "camera", "notify", "assist_satellite", "ai_task"}


def loose_entities(raw: dict, site: str = "") -> list[dict]:
    """HA entities on no device: YAML template, ping and REST sensors (the site checks, HVAC run hours, energy), or
    registry entries without one. These can be attached to a thing by entity id: "key" is how the model names it
    ("sensor.x" at the default site, "cabin:sensor.x" at another)."""
    site = site or R.DEFAULT
    reg = {e["entity_id"]: e for e in raw.get("entities") or []}
    out = []
    for s in raw.get("states") or []:
        eid = s["entity_id"]
        e = reg.get(eid)
        if eid.split(".", 1)[0] in SKIP_DOMAINS or (e and (e.get("device_id") or e.get("disabled_by"))):
            continue
        out.append({"entity_id": eid, "key": R.site_key(site, eid), "site": site,
                    "name": (s.get("attributes") or {}).get("friendly_name") or eid, "state": s.get("state")})
    return sorted(out, key=lambda x: x["entity_id"])


def influx_query(influx, flux: str):
    """influx: config.Influx (url, org, token)"""
    r = requests.post(f"{influx.url}/api/v2/query", params={"org": influx.org},
                      headers={"Authorization": f"Token {influx.token}", "Content-Type": "application/vnd.flux", "Accept": "application/csv"},
                      data=flux.encode(), timeout=30)
    r.raise_for_status()
    rows, head = [], None
    for line in r.text.splitlines():
        if not line.strip():
            head = None
            continue
        cells = line.split(",")
        if head is None:
            head = cells
            continue
        rows.append(dict(zip(head, cells)))
    return rows


def proxmox_guests(influx, bucket: str, site: str = "") -> list[Guest]:
    """Proxmox's node, guests and storage pools, from the metrics it writes (Datacenter -> Metric Server): no Proxmox
    API token. A pool ("local", "nas-backup") is a member like a guest: the disk it lives on."""
    rows = influx_query(influx, f'from(bucket: "{bucket}")\n  |> range(start: -1h)\n'
                        '  |> filter(fn: (r) => r._measurement == "system" and (r._field == "uptime" or (r.object == "storages" and r._field == "total")))\n'
                        '  |> group(columns: ["host", "object", "vmid"])\n  |> last()\n  |> keep(columns: ["host", "object", "vmid"])')
    out = {}
    for r in rows:
        obj = r.get("object", "")
        typ = "node" if obj == "nodes" else "storage" if obj == "storages" else obj if obj in ("qemu", "lxc") else ""
        if typ and r.get("host"):
            out[r["host"]] = Guest(host=r["host"], type=typ, vmid=r.get("vmid", ""), site=site)
    return list(out.values())
