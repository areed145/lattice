"""Load a small demo into a running Lattice: a customer namespace and a plant namespace, through the Python client.

    lattice &                                   # LATTICE_DATA_DIR=./data for a throwaway copy
    python examples/demo.py http://localhost:8095

Neither client is part of Lattice: this is what one looks like from the outside.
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


crm = Lattice(URL, "crm", token=TOKEN)
crm.put_ontology(onto("crm"))
crm.put_records("crm", [
    {"key": "C-100", "kind": "organization", "name": "Northwind Traders", "identifiers": {"domain": "northwind.example", "name": "Northwind Traders"},
     "attributes": {"industry": "Wholesale", "segment": "Mid-market"}},
    {"key": "C-101", "kind": "organization", "name": "Northwind Logistics", "identifiers": {"domain": "logistics.northwind.example"}},
    {"key": "P-1", "kind": "person", "name": "Ana Trujillo", "identifiers": {"email": "ana@northwind.example", "phone": "+1 555 0100"},
     "attributes": {"title": "Buyer"}},
    {"key": "P-2", "kind": "person", "name": "Thomas Hardy", "identifiers": {"email": "thomas@northwind.example", "phone": "+1 555 0100"}},
], replace=True)
crm.put_records("billing", [
    {"key": "ACCT-9", "kind": "account", "name": "Northwind - main", "attributes": {"currency": "USD", "terms": "net 30"}},
    {"key": "CUST-77", "kind": "organization", "name": "Northwind Traders, Inc.", "identifiers": {"tax_id": "12-3456789", "name": "Northwind Traders, Inc."}},
    {"key": "U-5", "kind": "person", "name": "A. Trujillo", "identifiers": {"email": "ANA@northwind.example"}, "attributes": {"title": "Purchasing lead"}},
], replace=True)
crm.put_records("support", [
    {"key": "u/812", "kind": "person", "name": "Ana T.", "identifiers": {"email": " ana@northwind.example ", "phone": "555-0100"}},
    {"key": "org/31", "kind": "organization", "name": "Northwind", "identifiers": {"domain": "www.northwind.example"}},
], replace=True)
crm.put_relations("crm", [
    {"type": "works_at", "from": "email=ana@northwind.example", "to": "domain=northwind.example", "valid_from": "2021-03-01"},
    {"type": "works_at", "from": "crm:P-2", "to": "crm:C-100", "valid_from": "2019-06-15"},
    {"type": "subsidiary_of", "from": "crm:C-101", "to": "crm:C-100"},
    {"type": "owns", "from": "crm:C-100", "to": "billing:ACCT-9"},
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
print("crm:", crm.info()["entities"], "entities;", "plant:", plant.info()["entities"], "entities")
