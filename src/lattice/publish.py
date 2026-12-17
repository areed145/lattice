"""The resolved graph into InfluxDB (config influxdb.bucket), where Grafana and anything else read it. Every run writes a full snapshot
with one timestamp; readers take the newest snapshot (rows with the newest er_node timestamp).

  er_node,thing=<id>                         label, kind, area, site, conn, integration, manufacturer, model, status,
                                             entities, unavailable, degree, pve, members (JSON), names (JSON)
  er_edge,s=<id>,t=<id>                      conn, why
  er_member,thing=<id>,source=<s>,key=<k>    label, integration, manufacturer, model, area, current, display
      source ha_device (key: device id), proxmox (key: host), ha_entity (key: entity id, "cabin:sensor.x" at a site
      other than the default, since each site can have a sensor.x; current=false for an id the
      entity had before a rename: its history in InfluxDB is under that id). For ha_entity, label is HA's name and
      display the preferred one ("Tempest · Temperature": the thing's name, then the entity's own): what dashboards
      and the digest show.
  site (a configured site, or shared) is a field, not a tag, so adding a site never splits a series.
  floor (er_node and ha_device rows) is the HA floor its area is on in its own site, "" for none; er_node also has
  floor_level (HA's floor number: 0 ground, 1 upstairs, -1 basement) when HA has one.
"""
from __future__ import annotations

import json
import time

import requests

from . import resolve as R


def _tag(v):
    return str(v).replace("\\", "\\\\").replace(",", "\\,").replace("=", "\\=").replace(" ", "\\ ").replace("\n", " ") or "-"


def _field(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return f"{v}i"
    if isinstance(v, float):
        return repr(v)
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def line(meas, tags, fields, ts):
    t = "".join(f",{k}={_tag(v)}" for k, v in tags.items())
    f = ",".join(f"{k}={_field(v)}" for k, v in fields.items() if v is not None)
    return f"{meas}{t} {f} {ts}"


def lines(graph, ts=None):
    ts = ts or int(time.time())
    out = []
    for t in graph["things"]:
        out.append(line("er_node", {"thing": t["id"]}, {
            "label": t["label"], "kind": t["kind"], "area": t["area"], "floor": t.get("floor") or "", "floor_level": t.get("floor_level"), "site": t.get("site") or R.DEFAULT, "conn": t["conn"], "integration": t["integration"],
            "manufacturer": t["manufacturer"], "model": t["model"], "status": t["status"], "entities": t["entities"],
            "unavailable": t["unavailable"], "degree": t["degree"], "pve": t["pve"], "storages": ",".join(t["storages"]),
            "members": json.dumps([{k: m[k] for k in ("source", "key", "name", "integration")} for m in t["members"]], ensure_ascii=False),
            # its box on the Topology page, when it has one
            **({"topo_x": float(t["topo"]["x"]), "topo_y": float(t["topo"]["y"]), "topo_w": float(t["topo"]["w"]), "topo_h": float(t["topo"]["h"]),
                "topo_status": t["topo"].get("status") or ""} if t.get("topo") else {}),
        }, ts))
        for m in t["members"]:
            out.append(line("er_member", {"thing": t["id"], "source": m["source"], "key": m["key"]},
                            {"label": m["name"], "integration": m["integration"], "manufacturer": m["manufacturer"],
                             "model": m["model"], "area": m["area"], "floor": m.get("floor") or "", "site": m.get("site") or R.DEFAULT, "current": True}, ts))
        current = set(t["entity_names"])
        for eid in t["entity_ids"]:
            out.append(line("er_member", {"thing": t["id"], "source": "ha_entity", "key": eid},
                            {"label": t["entity_names"].get(eid, eid), "current": eid in current,
                             "display": t.get("entity_display", {}).get(eid) or t["entity_names"].get(eid, eid)}, ts))
    for e in graph["edges"]:
        out.append(line("er_edge", {"s": e["s"], "t": e["t"]}, {"conn": e["conn"], "why": e["why"]}, ts))
    return out


def write(influx, graph):
    """influx: config.Influx (url, org, token, bucket)"""
    body = "\n".join(lines(graph))
    r = requests.post(f"{influx.url}/api/v2/write",
                      params={"org": influx.org, "bucket": influx.bucket, "precision": "s"},
                      headers={"Authorization": f"Token {influx.token}", "Content-Type": "text/plain; charset=utf-8"},
                      data=body.encode(), timeout=30)
    r.raise_for_status()
    return body.count("\n") + 1
