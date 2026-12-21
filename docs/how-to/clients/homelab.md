# Homelab on Lattice

Lattice began as the entity service in [areed145/homelab](https://github.com/areed145/homelab) (`entities/`, CT 111,
port 8095), where it read Home Assistant and Proxmox itself and kept the rules in `model.yaml`. Since 0.2 that
knowledge moves into a **homelab connector** in the homelab repository, and Lattice only resolves and serves. Homelab
keeps running its own entity service until the connector is proven.

## What moves where

| Today, in `entities/` | On Lattice |
|---|---|
| Reading HA's device, entity, area and floor registries over WebSocket | The connector reads them and pushes source `ha` (one per house: `ha_lake`, `ha_hewie`), keyed by registry id. |
| Proxmox guests from InfluxDB metrics | The connector pushes source `proxmox`, keyed `<house>/<host>`. |
| Name matching, MAC and IP matching | Ontology identifiers: `mac` exact and unique, `name` suggest (with HomeKit's `:21068` stripped), `ip` lookup. Names carry the house (`lake/Living Room`) so the houses never mix. |
| `things` (the switch, the modem) | Records from source `manual`, written by the connector from a YAML file in the homelab repo. |
| `links`, integration rules, "connected via", services | The connector works out each device's uplink as today and pushes `connects_to` and `runs_on` relations. |
| `aliases` and `not_aliases` | Decisions, imported once from `model.yaml`, then made in Lattice's UI. |
| `overrides` (name, area) | Overrides on the entity, set in Lattice's UI. |
| The entity id ledger | `previous_keys` and an `entity_ids` attribute on each HA record. |
| Publishing `er_node`, `er_edge`, `er_member` to InfluxDB | The connector reads `/graph` after each sync and writes the same measurements, so Grafana and the digest don't change. |

The ontology lives with the connector in the homelab repository, not in Lattice. A working draft of it, and example
data for both houses run through every workflow, is in
[`examples/usecases/homelab/`](https://github.com/areed145/lattice/tree/HEAD/examples/usecases/homelab): see
[Three use cases, tested](../../project/use-cases.md#homelab).

## Steps

1. Write the connector in homelab (`entities/connector.py`), reusing today's `sources.py` and the uplink rules from
   `resolve.py`, with the Python client.
2. Run Lattice on a spare port beside the entity service, and the connector against it. Compare the entity and
   relation counts, and the suggestions, with today's map.
3. Import today's aliases, rejected pairs and overrides as decisions and overrides.
4. Point the InfluxDB publishing at the connector's output and check Grafana's Device map.
5. Move Lattice to port 8095, stop `entities`, and remove the service code from homelab's `entities/`.
