"""The homelab use case: devices, sensors and the network across two houses, Lake and Hewie.

Seven sources, as a homelab connector would send them: Home Assistant in each house (devices, areas, floors and the
sensors on each device), Zigbee2MQTT in each house, the UniFi controller (both sites), Proxmox and a hand-kept YAML
of the things no system reports (the houses, the modem, the switches). The connector qualifies every name and
HA entity id with its house, so the two houses never mix.

Lattice holds what exists and how it connects. Sensor readings stay in InfluxDB and dashboards in Grafana; they
keep references (an HA entity id, a MAC) that Lattice resolves, listed in data/external/.

What happens over four syncs:
  01-first         everything, as onboarding sees it. A Pi with two NICs, a server whose serial was typed wrong in
                   the YAML, an access point nobody adopted yet, a phone with a private MAC, cloud devices with no MAC.
  02-next-week     the garage plug dies and a new one is paired, a VM is cloned with its parent's MAC, the phone
                   rotates its MAC, IP addresses move, two new devices.
  03-next-month    the old thermostat is gone, the robot vacuum's integration is re-added (new registry id, with
                   previous_keys), a new sensor on most climate devices.
  04-fixes         after review: the serial is fixed in the YAML, the clone gets its own MAC, the AP is adopted.

    python examples/usecases/homelab/generate.py
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from dataset import Dataset  # noqa: E402

SYNCS = ["01-first", "02-next-week", "03-next-month", "04-fixes"]
R = random.Random(145)


def mac(oui="b8:27:eb"):
    return oui + ":" + ":".join(f"{R.randrange(256):02x}" for _ in range(3))


def ieee():
    return "0x" + "".join(f"{R.randrange(256):02x}" for _ in range(8))


def regid():
    return "".join(R.choice("0123456789abcdef") for _ in range(32))


def slug(s):
    return "".join(c if c.isalnum() else "_" for c in s.lower()).strip("_")


HOUSES = {
    "lake": {"label": "Lake", "floors": {"Main": ["Living Room", "Kitchen", "Dining Room", "Office", "Entry", "Porch"],
                                         "Upstairs": ["Primary Bedroom", "Guest Room", "Bathroom", "Loft"],
                                         "Basement": ["Utility", "Garage", "Rack"]}, "subnet": "10.1"},
    "hewie": {"label": "Hewie", "floors": {"Ground": ["Living Room", "Kitchen", "Office", "Laundry", "Patio"],
                                           "Upper": ["Bedroom", "Nursery", "Bathroom"],
                                           "Outbuilding": ["Garage", "Workshop"]}, "subnet": "10.2"},
}

# (name, area, category, protocol, manufacturer as HA says it, as Zigbee2MQTT or UniFi says it, model, sensors)
ZIGBEE = [
    ("{a} Lamp", "light", "Signify Netherlands B.V.", "Philips", "LCA001", ["power"]),
    ("{a} Motion", "sensor", "LUMI", "Aqara", "RTCGQ11LM", ["occupancy", "illuminance", "battery"]),
    ("{a} Climate", "sensor", "LUMI", "Aqara", "WSDCGQ11LM", ["temperature", "humidity", "battery"]),
    ("{a} Plug", "switch", "IKEA of Sweden", "IKEA", "E1603", ["power", "energy"]),
    ("{a} Door", "sensor", "LUMI", "Aqara", "MCCGQ11LM", ["contact", "battery"]),
]
WIFI = [
    ("{a} Speaker", "media", "Sonos", "Sonos, Inc.", "One SL", ["volume"]),
    ("{a} TV", "media", "LG Electronics", "LG Electronics", "OLED55C2", ["state"]),
    ("{a} Camera", "camera", "Ubiquiti", "Ubiquiti Inc.", "G4 Instant", ["motion"]),
]


def plan():
    """every device in both houses, with the syncs it exists in"""
    things = []
    for h, H in HOUSES.items():
        areas = [(f, a) for f, aa in H["floors"].items() for a in aa]
        for i, (floor, area) in enumerate(areas):
            picks = [ZIGBEE[i % len(ZIGBEE)], ZIGBEE[(i + 2) % len(ZIGBEE)]]
            if i % 3 == 0:
                picks.append(WIFI[i % len(WIFI)])
            for tpl in picks:
                name, cat, ha_mfr, other_mfr, model, sensors = tpl
                zig = tpl in ZIGBEE
                things.append({"house": h, "floor": floor, "area": area, "name": name.format(a=area), "category": cat,
                               "ha_mfr": ha_mfr, "mfr": other_mfr, "model": model, "sensors": list(sensors),
                               "zigbee": ieee() if zig else None, "macs": [] if zig else [mac("5c:aa:fd" if cat == "media" else "f4:e2:c6")],
                               "id": f"{h}/{slug(name.format(a=area))}", "syncs": set(SYNCS)})
    return things


def main():
    ds = Dataset(SYNCS)
    devices = plan()
    by_id = {d["id"]: d for d in devices}

    # the network gear and servers, from the hand-kept YAML (and UniFi, for its own devices)
    gear = []
    for h in HOUSES:
        gear += [
            {"id": f"{h}/modem", "house": h, "name": "Modem", "kind": "network", "category": "modem", "mac": mac("00:1d:d5"), "unifi": False},
            {"id": f"{h}/gateway", "house": h, "name": "Gateway", "kind": "network", "category": "router", "mac": mac("24:5a:4c"), "unifi": True, "up": f"{h}/modem"},
            {"id": f"{h}/switch", "house": h, "name": "Core Switch", "kind": "network", "category": "switch", "mac": mac("24:5a:4c"), "unifi": True, "up": f"{h}/gateway"},
            {"id": f"{h}/ap-main", "house": h, "name": "AP Main", "kind": "network", "category": "ap", "mac": mac("24:5a:4c"), "unifi": True, "up": f"{h}/switch"},
            {"id": f"{h}/ap-upper", "house": h, "name": "AP Upper", "kind": "network", "category": "ap", "mac": mac("24:5a:4c"), "unifi": True, "up": f"{h}/switch"},
        ]
    # an AP in Hewie's garage, plugged in but not adopted until the fixes: clients already name it as their uplink
    ap_garage = {"id": "hewie/ap-garage", "house": "hewie", "name": "AP Garage", "kind": "network", "category": "ap",
                 "mac": mac("24:5a:4c"), "unifi": True, "up": "hewie/switch", "from": "04-fixes"}
    gear.append(ap_garage)
    gmap = {g["id"]: g for g in gear}

    servers = {
        "lake/pve1": {"house": "lake", "node": "pve1", "serial": "J301XK2A", "mac": mac("a8:a1:59"), "typo": "J301XKZA"},
        "lake/pve2": {"house": "lake", "node": "pve2", "serial": "J301XK7Q", "mac": mac("a8:a1:59")},
        "hewie/pve3": {"house": "hewie", "node": "pve3", "serial": "MXQ4120B", "mac": mac("a8:a1:59")},
    }
    guests = [
        ("lake/pve1", 100, "homeassistant", "vm"), ("lake/pve1", 101, "influxdb", "lxc"), ("lake/pve1", 102, "grafana", "lxc"),
        ("lake/pve1", 103, "unifi", "lxc"), ("lake/pve2", 110, "zigbee2mqtt", "lxc"), ("lake/pve2", 111, "lattice", "lxc"),
        ("lake/pve2", 112, "plex", "vm"), ("hewie/pve3", 200, "homeassistant", "vm"), ("hewie/pve3", 201, "zigbee2mqtt", "lxc"),
        ("hewie/pve3", 202, "pihole", "lxc"),
    ]
    guests = [{"id": f"{n.split('/')[0]}/{name}", "node": n, "vmid": vmid, "name": name, "type": t, "mac": mac("bc:24:11")}
              for n, vmid, name, t in guests]
    clone = {"id": "hewie/pihole-test", "node": "hewie/pve3", "vmid": 203, "name": "pihole-test", "type": "lxc",
             "mac": guests[-1]["mac"], "from": "02-next-week", "own_mac": mac("bc:24:11")}

    # devices with a story
    pi = {"id": "lake/octopi", "house": "lake", "floor": "Basement", "area": "Utility", "name": "OctoPi", "category": "computer",
          "ha_mfr": "Raspberry Pi", "mfr": "Raspberry Pi Trading Ltd", "model": "Pi 4B", "sensors": ["cpu_temperature"],
          "zigbee": None, "macs": [mac("dc:a6:32"), mac("dc:a6:32")], "syncs": set(SYNCS)}       # eth0 and wlan0
    printer = {"id": "lake/office_printer", "house": "lake", "floor": "Main", "area": "Office", "name": "Office Printer",
               "category": "printer", "ha_mfr": "Brother", "mfr": "Brother Industries", "model": "HL-L2350DW", "sensors": ["toner"],
               "zigbee": None, "macs": [mac("3c:2a:f4")], "ha_no_mac": True, "syncs": set(SYNCS)}
    phone = {"id": "lake/adams_iphone", "house": "lake", "floor": "Main", "area": "", "name": "Adam's iPhone", "category": "phone",
             "ha_mfr": "Apple", "mfr": "Apple, Inc.", "model": "iPhone15,2", "sensors": ["battery", "steps"], "zigbee": None,
             "macs": [mac("7a:11:3e")], "ha_no_mac": True, "rotate": {"02-next-week": mac("6e:42:9a")}, "syncs": set(SYNCS)}
    echo = {"id": "hewie/echo", "house": "hewie", "floor": "Ground", "area": "Kitchen", "name": "Kitchen Speaker",
            "category": "media", "ha_mfr": None, "mfr": "Amazon Technologies Inc.", "model": "Echo Dot", "sensors": [],
            "zigbee": None, "macs": [mac("44:00:49")], "unifi_only": True, "syncs": set(SYNCS)}
    sonos = {"id": "hewie/kitchen_speaker", "house": "hewie", "floor": "Ground", "area": "Kitchen", "name": "Kitchen Speaker",
             "category": "media", "ha_mfr": "Sonos", "mfr": "Sonos, Inc.", "model": "Era 100", "sensors": ["volume"],
             "zigbee": None, "macs": [mac("5c:aa:fd")], "syncs": set(SYNCS), "ha_only": True, "ha_no_mac": True}
    thermostat = {"id": "hewie/old_thermostat", "house": "hewie", "floor": "Ground", "area": "Living Room", "name": "Thermostat",
                  "category": "climate", "ha_mfr": "ecobee", "mfr": "ecobee Inc.", "model": "ecobee3 lite", "sensors": ["temperature", "hvac_action"],
                  "zigbee": None, "macs": [mac("44:61:32")], "syncs": {"01-first", "02-next-week"}}
    vacuum = {"id": "hewie/robot_vacuum", "house": "hewie", "floor": "Ground", "area": "Living Room", "name": "Robot Vacuum",
              "category": "vacuum", "ha_mfr": "Roborock", "mfr": "Roborock", "model": "S7", "sensors": ["battery", "status"],
              "zigbee": None, "macs": [], "rekey": "03-next-month", "syncs": set(SYNCS)}
    garage_cam = {"id": "hewie/garage_camera", "house": "hewie", "floor": "Outbuilding", "area": "Garage", "name": "Garage Camera",
                  "category": "camera", "ha_mfr": "Ubiquiti", "mfr": "Ubiquiti Inc.", "model": "G4 Bullet", "sensors": ["motion"],
                  "zigbee": None, "macs": [mac("f4:e2:c6")], "uplink": "hewie/ap-garage", "syncs": set(SYNCS)}
    new_tv = {"id": "hewie/nursery_monitor", "house": "hewie", "floor": "Upper", "area": "Nursery", "name": "Nursery Monitor",
              "category": "camera", "ha_mfr": "Nanit", "mfr": "Nanit", "model": "Pro", "sensors": ["temperature", "humidity"],
              "zigbee": None, "macs": [mac("70:2a:d5")], "syncs": {"02-next-week", "03-next-month", "04-fixes"}}
    new_lock = {"id": "lake/front_door_lock", "house": "lake", "floor": "Main", "area": "Entry", "name": "Front Door Lock",
                "category": "lock", "ha_mfr": "Yale", "mfr": "Yale", "model": "YRD256", "sensors": ["lock", "battery"],
                "zigbee": ieee(), "macs": [], "syncs": {"02-next-week", "03-next-month", "04-fixes"}}
    old_plug = by_id["lake/garage_plug"]
    old_plug["syncs"] = {"01-first"}
    new_plug = {**old_plug, "id": "lake/garage_plug_2", "zigbee": ieee(), "syncs": {"02-next-week", "03-next-month", "04-fixes"}}
    devices += [pi, printer, phone, echo, sonos, thermostat, vacuum, garage_cam, new_tv, new_lock, new_plug]
    # a router whose mesh child still names it after it left (the child's parent is a router nobody reports)
    ghost_parent = ieee()
    orphan = next(d for d in devices if d["house"] == "hewie" and d["zigbee"] and d["category"] == "sensor")

    reg = {}

    def ha_key(d, sync):
        if d.get("rekey") and SYNCS.index(sync) >= SYNCS.index(d["rekey"]):
            return reg.setdefault((d["id"], 2), regid())
        return reg.setdefault((d["id"], 1), regid())

    for si, sync in enumerate(SYNCS):
        for h, H in HOUSES.items():
            src_ha, src_z = f"ha_{h}", f"z2m_{h}"
            ds.touch(sync, src_ha)
            ds.touch(sync, src_z)
            # floors and areas
            for floor, areas in H["floors"].items():
                fid = f"{h}/floor/{slug(floor)}"
                ds.record(sync, src_ha, fid, {"key": f"floor/{slug(floor)}", "kind": "floor", "name": f"{h}/{floor}",
                                              "identifiers": {"area": f"{h}/floor/{slug(floor)}"}})
                ds.relation(sync, src_ha, {"type": "part_of", "from": f"{src_ha}:floor/{slug(floor)}", "to": f"manual:site/{h}"}, fid, f"{h}/site")
                for a in areas:
                    aid = f"{h}/area/{slug(a)}"
                    ds.record(sync, src_ha, aid, {"key": f"area/{slug(a)}", "kind": "area", "name": f"{h}/{a}",
                                                  "identifiers": {"area": f"{h}/{slug(a)}"}})
                    ds.relation(sync, src_ha, {"type": "part_of", "from": f"{src_ha}:area/{slug(a)}", "to": f"{src_ha}:floor/{slug(floor)}"}, aid, fid)
        # devices
        for d in devices:
            if sync not in d["syncs"]:
                continue
            h = d["house"]
            src_ha, src_z = f"ha_{h}", f"z2m_{h}"
            full = f"{h}/{d['name']}"
            macs = list(d["macs"])
            if d.get("rotate") and sync in d["rotate"]:
                macs = [d["rotate"][sync]]
            if d.get("rotate") and si > SYNCS.index(next(iter(d["rotate"]))):
                macs = [d["rotate"][next(iter(d["rotate"]))]]
            if not d.get("unifi_only"):
                k = ha_key(d, sync)
                prev = [reg[(d["id"], 1)]] if d.get("rekey") and (d["id"], 2) in reg and k == reg[(d["id"], 2)] else []
                ha_ids = {"name": full}
                if macs and not d.get("ha_no_mac"):
                    ha_ids["mac"] = macs if d["id"] != "lake/octopi" else d["macs"]
                if d["zigbee"]:
                    ha_ids["zigbee"] = d["zigbee"]
                ds.record(sync, src_ha, d["id"], {"key": k, "kind": "device", "name": full, "identifiers": ha_ids,
                                                  "previous_keys": prev,
                                                  "attributes": {"house": h, "area": d["area"], "category": d["category"],
                                                                 "manufacturer": d["ha_mfr"], "model": d["model"],
                                                                 "integration": "zha" if d["zigbee"] else "network"}})
                if d["area"]:
                    ds.relation(sync, src_ha, {"type": "located_in", "from": f"{src_ha}:{k}", "to": f"{src_ha}:area/{slug(d['area'])}"},
                                d["id"], f"{h}/area/{slug(d['area'])}")
                sensors = list(d["sensors"]) + (["signal_strength"] if si >= 2 and d["category"] in ("sensor",) and "temperature" in d["sensors"] else [])
                for s in sensors:
                    eid = f"{h}/sensor.{d['id'].split('/')[1]}_{s}"
                    skey = reg.setdefault((eid,), regid())
                    ds.record(sync, src_ha, eid, {"key": skey, "kind": "sensor", "name": f"{full} {s.replace('_', ' ')}",
                                                  "identifiers": {"entity_id": eid},
                                                  "attributes": {"house": h, "device_class": s, "unit": {"temperature": "°F", "humidity": "%", "power": "W",
                                                                                                         "energy": "kWh", "battery": "%"}.get(s)}})
                    ds.relation(sync, src_ha, {"type": "part_of", "from": f"{src_ha}:{skey}", "to": f"{src_ha}:{k}"}, eid, d["id"])
                    if sync == SYNCS[-1]:
                        ds.external("influxdb_series", f"entity_id={eid}", eid, measurement=s, tag=f"entity_id={eid.split('/', 1)[1]}", house=h)
            if d["zigbee"]:
                parent = ghost_parent if d is orphan else None
                ds.record(sync, src_z, d["id"], {"key": d["zigbee"], "kind": "device", "name": full,
                                                 "identifiers": {"zigbee": d["zigbee"], "name": full},
                                                 "attributes": {"manufacturer": d["mfr"], "model": d["model"],
                                                                "power_source": "Mains" if d["category"] in ("light", "switch") else "Battery"}})
                if parent:
                    ds.relation(sync, src_z, {"type": "connects_to", "from": f"{src_z}:{d['zigbee']}", "to": f"zigbee={parent}"}, d["id"], None)
            for m in macs if not d.get("ha_only") else []:
                ukey = f"{h}/{m}"
                up = d.get("uplink") or (f"{h}/ap-main" if R.random() < 0.6 else f"{h}/ap-upper")
                hostname = full.replace(" ", "-").replace("'", "").lower()
                ds.record(sync, "unifi", d["id"], {"key": ukey, "kind": "device", "name": hostname,
                                                   "identifiers": {"mac": m, "ip": f"{HOUSES[h]['subnet']}.20.{R.randrange(2, 250)}", "name": hostname},
                                                   "attributes": {"site": h, "vendor": d["mfr"], "network": "IoT" if d["category"] != "computer" else "LAN"}})
                ds.relation(sync, "unifi", {"type": "connects_to", "from": f"unifi:{ukey}", "to": f"mac={gmap[up]['mac']}"}, d["id"], up)
        # network gear
        for g in gear:
            if g.get("from") and si < SYNCS.index(g["from"]):
                continue
            h = g["house"]
            ds.record(sync, "manual", g["id"], {"key": g["id"], "kind": "network", "name": f"{h}/{g['name']}",
                                                "identifiers": {"mac": g["mac"]}, "attributes": {"house": h, "category": g["category"]}})
            ds.relation(sync, "manual", {"type": "located_in", "from": f"manual:{g['id']}", "to": f"manual:site/{h}"}, g["id"], f"{h}/site")
            if g.get("up"):
                ds.relation(sync, "manual", {"type": "connects_to", "from": f"manual:{g['id']}", "to": f"manual:{g['up']}"}, g["id"], g["up"])
            if g["unifi"]:
                ds.record(sync, "unifi", g["id"], {"key": f"{h}/{g['mac']}", "kind": "network", "name": f"{h}/{g['name'].lower().replace(' ', '-')}",
                                                   "identifiers": {"mac": g["mac"], "ip": f"{HOUSES[h]['subnet']}.0.{2 + gear.index(g)}"},
                                                   "attributes": {"site": h, "vendor": "Ubiquiti Inc.", "model": {"router": "UDM-Pro", "switch": "USW-24-PoE", "ap": "U6-Pro"}[g["category"]]}})
        for h, H in HOUSES.items():
            ds.record(sync, "manual", f"{h}/site", {"key": f"site/{h}", "kind": "site", "name": H["label"], "attributes": {"subnet": H["subnet"] + ".0.0/16"}})
        # servers and guests
        ds.touch(sync, "proxmox")
        for sid, s in servers.items():
            h = s["house"]
            fixed = si >= SYNCS.index("04-fixes")
            ds.record(sync, "manual", sid, {"key": sid, "kind": "server", "name": f"{h}/{s['node']}",
                                            "identifiers": {"serial": s["serial"] if fixed or "typo" not in s else s["typo"], "mac": s["mac"]},
                                            "attributes": {"house": h, "rack": "Rack" if h == "lake" else "Workshop", "purchased": "2022-11-04"}})
            ds.record(sync, "proxmox", sid, {"key": sid, "kind": "server", "name": f"{h}/{s['node']}",
                                             "identifiers": {"serial": s["serial"], "mac": s["mac"], "name": f"{h}/{s['node']}"},
                                             "attributes": {"pve_version": "8.3.2" if si < 2 else "8.3.4", "cpus": 16, "memory_gb": 64}})
            ds.relation(sync, "manual", {"type": "connects_to", "from": f"manual:{sid}", "to": f"manual:{h}/switch"}, sid, f"{h}/switch")
            ds.relation(sync, "manual", {"type": "located_in", "from": f"manual:{sid}", "to": f"manual:site/{h}"}, sid, f"{h}/site")
        for g in guests + [clone]:
            if g.get("from") and si < SYNCS.index(g["from"]):
                continue
            h = g["node"].split("/")[0]
            m = g["own_mac"] if g is clone and si >= SYNCS.index("04-fixes") else g["mac"]
            key = f"{h}/{g['vmid']}"
            ds.record(sync, "proxmox", g["id"], {"key": key, "kind": "guest", "name": f"{h}/{g['name']}",
                                                 "identifiers": {"mac": m, "name": f"{h}/{g['name']}"},
                                                 "attributes": {"type": g["type"], "vmid": g["vmid"], "node": g["node"].split("/")[1]}})
            ds.relation(sync, "proxmox", {"type": "runs_on", "from": f"proxmox:{key}", "to": f"proxmox:{g['node']}"}, g["id"], g["node"])
            if g is not clone or si >= SYNCS.index("04-fixes"):
                ukey = f"{h}/{m}"
                ds.record(sync, "unifi", g["id"], {"key": ukey, "kind": "device", "name": f"{h}/{g['name']}",
                                                   "identifiers": {"mac": m, "ip": f"{HOUSES[h]['subnet']}.10.{g['vmid'] % 250}", "name": f"{h}/{g['name']}"},
                                                   "attributes": {"site": h, "vendor": "Proxmox Server Solutions GmbH", "network": "LAN"}})
    # Grafana's device map and the digest keep their own data; they find a device by MAC or a guest by its node and id
    for d in devices:
        if SYNCS[-1] in d["syncs"] and d["macs"] and not d.get("ha_only"):
            ds.external("grafana_device_map", f"mac={list(d.get('rotate', {}).values())[-1] if d.get('rotate') else d['macs'][0]}", d["id"])
    for g in guests:
        ds.external("grafana_device_map", f"proxmox:{g['node'].split('/')[0]}/{g['vmid']}", g["id"])
    ds.write(os.path.join(HERE, "data"))


if __name__ == "__main__":
    main()
