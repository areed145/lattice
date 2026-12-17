# How it works

Every `refresh_seconds`, and right after each edit, Lattice runs the same pipeline:

```mermaid
flowchart LR
  HA[Home Assistant<br>registries] --> R
  PX[Proxmox metrics<br>in InfluxDB] --> R
  M[model.yaml] --> R
  R[Resolve] --> S[Suggest]
  R --> P[Publish]
  P --> I[(InfluxDB)]
  R --> A[/api/graph/]
```

## 1. Read

- **Home Assistant**, per site, over the WebSocket API: the device, entity, area and floor registries, config
  entries and current states. These are read-only commands. A device's IP addresses come from `*_ip` sensors and its
  integration's title, except where HA reaches it through a server on another machine (NUT, MQTT, Z-Wave JS).
- **Proxmox**, per site, from the metrics it writes to InfluxDB: its node, guests and storage pools in the last hour.
- **The ledger**: every entity id each registry entry has had. HA keeps a registry id when an entity is renamed;
  InfluxDB starts a new series. The ledger joins the two.

A source that fails keeps its last good data, and its status pill says what went wrong.

## 2. Resolve

Resolution is a union-find over references that refuses any join a `not_aliases` pair forbids.

1. Each model thing takes its listed members, and every HA device in its site named like it.
2. Accepted aliases join their pairs.
3. Within one site, HA devices with the same name (or the same name set in the UI) are one thing.

Each group becomes a thing. Its id is the model thing's id, or `d:<device id>` for its oldest HA device, or
`pve:<host>` for a Proxmox guest nothing else knows.

Then each thing gets its uplink, first match wins:

1. A `links` entry or a `devices` rule set in the model.
2. Home Assistant's "connected via" (a Zigbee device through its coordinator).
3. An `integrations` rule for its integration, in its site.
4. HA service entries and `runs_on` integrations run on that site's Home Assistant thing.
5. Anything else hangs off that site's Home Assistant by `integration`.

Devices folded into a model thing, and observers like Ping, add no connections of their own. Proxmox guests run on
their site's node.

## 3. Pin

References by name that now name exactly one device are rewritten to registry ids, and joins made by name this run
are written into the model as members and aliases. A rename in HA or in the UI can't undo either.

## 4. Suggest

Pairs of things that look alike are listed with a score: the same MAC (95%), the same IP (90%), the same name
ignoring noise words (85%), or one name inside the other when either thing is alone. Pairs from two sites, pairs of
services, and rejected pairs are never suggested.

## 5. Publish

The whole graph is written to InfluxDB as one snapshot with one timestamp. See [the data](../reference/influxdb.md).

## Display names

Lattice gives each entity one name to use everywhere: the thing's name, then what the entity is, such as
"Tempest · Temperature". HA's habit of repeating the device's name in the entity's ("NUC Proxmox round trip" on
"NUC · Proxmox") is trimmed, and an entity named only for its thing is just the thing.
