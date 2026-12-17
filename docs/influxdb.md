# Data in InfluxDB

Each run writes a full snapshot to `influxdb.bucket` with one timestamp. Readers take the newest snapshot: the rows
with the newest `er_node` timestamp.

## er_node

One row per thing. Tag: `thing` (its id).

| Field | What it is |
|---|---|
| `label` | Its name. |
| `kind` | `infrastructure`, `hub`, `device` or `service`. |
| `site` | Its site, or `shared`. A field, not a tag, so adding a site never splits a series. |
| `area`, `floor`, `floor_level` | Its area, the HA floor that area is on, and HA's floor number (0 ground, 1 upstairs). |
| `conn` | How it connects up. |
| `integration`, `manufacturer`, `model` | From its HA devices. |
| `status` | `online`, `partial`, `offline` (by unavailable entities) or `not in HA`. |
| `entities`, `unavailable`, `degree` | Counts. |
| `pve`, `storages` | Its Proxmox node or guest, and pools, for CPU, memory and disk panels. |
| `members` | JSON: `[{source, key, name, integration}]`. |
| `topo_x`, `topo_y`, `topo_w`, `topo_h`, `topo_status` | Its box on a topology diagram, when it has one. |

## er_edge

One row per connection. Tags: `s` (from) and `t` (to). Fields: `conn`, and `why` (`model link`, `set here`,
`HA: connected via`, `integration rule`, `HA service`, `HA integration`, `Proxmox guest`).

## er_member

One row per member. Tags: `thing`, `source`, `key`.

| source | key | Notes |
|---|---|---|
| `ha_device` | device id | `label`, `integration`, `manufacturer`, `model`, `area`, `floor`, `site`. |
| `proxmox` | host | |
| `ha_entity` | entity id (`cabin:sensor.x` at another site) | `label` is HA's name, `display` the one to show. `current=false` for an id the entity had before a rename: its history is under that id. |

## In Grafana

A starting point for the newest snapshot of all things, in Flux:

```flux
last = from(bucket: "homeassistant") |> range(start: -1h)
  |> filter(fn: (r) => r._measurement == "er_node") |> group() |> last() |> findColumn(fn: (key) => true, column: "_time")
from(bucket: "homeassistant") |> range(start: -1h)
  |> filter(fn: (r) => r._measurement == "er_node" and r._time == last[0])
  |> pivot(rowKey: ["thing"], columnKey: ["_field"], valueColumn: "_value")
```

To show a thing's history under one name, join `er_member` rows with `source == "ha_entity"` to your entity data on
`key`, and use `display`.
