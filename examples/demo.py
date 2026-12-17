"""Load a small demo into a running Lattice: a homelab namespace and a plant namespace, through the Python client.

    lattice &                                   # LATTICE_DATA_DIR=./data for a throwaway copy
    python examples/demo.py http://localhost:8095

Neither connector is part of Lattice: this is what one looks like from the outside.
"""
import os
import sys

import yaml

from lattice.client import Lattice

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8095"
HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.environ.get("LATTICE_TOKEN")


def onto(name):
    with open(os.path.join(HERE, name, "ontology.yaml")) as f:
        return yaml.safe_load(f)


home = Lattice(URL, "homelab", token=TOKEN)
home.put_ontology(onto("homelab"))
home.put_records("ha", [
    {"key": "d1", "kind": "device", "name": "eero Pro 6 Office", "identifiers": {"mac": "f0:b6:61:00:00:01", "name": "eero Pro 6 Office"},
     "attributes": {"manufacturer": "eero", "model": "Pro 6", "area": "Office", "site": "lake"}},
    {"key": "d2", "kind": "device", "name": "Front Yard Camera", "identifiers": {"name": "Front Yard Camera"},
     "attributes": {"manufacturer": "Reolink", "area": "Front yard", "site": "lake"}},
    {"key": "d3", "kind": "device", "name": "Front Yard Camera:21068", "identifiers": {"name": "Front Yard Camera:21068"},
     "attributes": {"integration": "homekit_controller", "site": "lake"}},
    {"key": "d4", "kind": "device", "name": "Zigbee coordinator", "identifiers": {"serial": "ZBT-1-0042"}, "attributes": {"site": "lake"}},
    {"key": "d5", "kind": "device", "name": "Porch light", "attributes": {"area": "Porch", "site": "lake"}},
    {"key": "d6", "kind": "service", "name": "Home Assistant", "attributes": {"version": "2026.12.1", "site": "lake"}},
], replace=True)
home.put_records("proxmox", [
    {"key": "lake/nuc", "kind": "host", "name": "nuc", "identifiers": {"mac": "1c:69:7a:00:00:10", "hostname": "nuc.lan"}},
    {"key": "lake/101", "kind": "guest", "name": "homeassistant", "identifiers": {"mac": "bc:24:11:00:01:01", "hostname": "homeassistant"},
     "attributes": {"vmid": 101}},
    {"key": "lake/111", "kind": "guest", "name": "lattice", "identifiers": {"hostname": "lattice"}, "attributes": {"vmid": 111}},
], replace=True)
home.put_records("router", [
    {"key": "lease-1", "name": "nuc", "identifiers": {"mac": "1C-69-7A-00-00-10", "ip": "192.0.2.10"}},
    {"key": "lease-2", "name": "homeassistant", "identifiers": {"mac": "BC:24:11:00:01:01", "ip": "192.0.2.20"}},
    {"key": "lease-3", "name": "eero", "identifiers": {"mac": "F0:B6:61:00:00:01", "ip": "192.0.2.1"}},
], replace=True)
home.put_records("manual", [
    {"key": "internet", "kind": "network", "name": "Internet"},
    {"key": "lake", "kind": "site", "name": "Lake house"},
    {"key": "switch", "kind": "device", "name": "Office switch", "attributes": {"area": "Office"}},
], replace=True)
home.put_relations("manual", [
    {"type": "connects_to", "from": "mac=f0:b6:61:00:00:01", "to": "manual:internet"},
    {"type": "connects_to", "from": "manual:switch", "to": "mac=f0:b6:61:00:00:01"},
    {"type": "connects_to", "from": "proxmox:lake/nuc", "to": "manual:switch"},
    {"type": "runs_on", "from": "proxmox:lake/101", "to": "proxmox:lake/nuc"},
    {"type": "runs_on", "from": "proxmox:lake/111", "to": "proxmox:lake/nuc"},
    {"type": "runs_on", "from": "ha:d6", "to": "proxmox:lake/101"},
    {"type": "connects_to", "from": "ha:d2", "to": "mac=f0:b6:61:00:00:01", "attributes": {"via": "wi-fi"}},
    {"type": "connects_to", "from": "ha:d4", "to": "proxmox:lake/nuc", "attributes": {"via": "usb"}},
    {"type": "connects_to", "from": "ha:d5", "to": "ha:d4", "attributes": {"via": "zigbee"}},
    *[{"type": "located_in", "from": r, "to": "manual:lake"} for r in ("manual:switch", "proxmox:lake/nuc", "ha:d1", "ha:d2", "ha:d5")],
], replace=True)

plant = Lattice(URL, "plant", token=TOKEN)
plant.put_ontology(onto("plant"))
plant.put_records("sap", [
    {"key": "OSB", "kind": "facility", "name": "Osprey B"},
    {"key": "OSB-20-PT1001A", "kind": "tag", "name": "Export pump A discharge pressure", "identifiers": {"tag_key": "20-PT-1001A"}},
    {"key": "OSB-20-P1001A", "kind": "tag", "name": "Oil export pump A", "identifiers": {"tag_key": "20-P-1001A", "description": "oil export pump a"}},
    {"key": "10004711", "kind": "equipment", "name": "Export pump", "identifiers": {"serial": "SN40123"},
     "attributes": {"manufacturer": "Sulzer", "model": "MSD-D 4x6x11"}},
], replace=True)
plant.put_records("maximo", [
    {"key": "OSB/20/P-1001A", "kind": "tag", "name": "OIL EXPORT PUMP A", "identifiers": {"tag_key": "20P1001A"}},
    {"key": "A-77120", "kind": "equipment", "identifiers": {"serial": "sn40123"}, "attributes": {"manufacturer": "SULZER PUMPS"}},
], replace=True)
plant.put_records("jde", [
    {"key": "880211", "kind": "tag", "name": "OIL EXPORT PUMP - 27-P1001-A", "identifiers": {"description": "oil export pump  a."}},
], replace=True)
plant.put_relations("sap", [
    {"type": "installed_at", "from": "serial=SN40123", "to": "tag_key=20-P-1001A", "valid_from": "2023-04-01"},
    {"type": "part_of", "from": "tag_key=20-PT-1001A", "to": "tag_key=20-P-1001A"},
    {"type": "part_of", "from": "tag_key=20-P-1001A", "to": "sap:OSB"},
], replace=True)
print("homelab:", home.info()["entities"], "entities;", "plant:", plant.info()["entities"], "entities")
