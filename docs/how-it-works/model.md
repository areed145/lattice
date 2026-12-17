# The model

The model is the part of the answer only you know: the switch and the modem that aren't in Home Assistant, how
things connect, and which pairs are or aren't one thing. It is YAML, edited from the UI, kept at
`<data_dir>/model.yaml`. `GET /api/model.yaml` returns it, so you can copy it into Git on a schedule. On first start
Lattice seeds it from `<data_dir>/seed/model.yaml` when that exists.

A starting model is in [`examples/model.yaml`](https://github.com/areed145/lattice/blob/main/examples/model.yaml).

## References

Everywhere the model names something, it uses a reference:

| Reference | Means |
|---|---|
| `nuc` | A thing from the model's `things`. |
| `@Name` | The HA device with that name (`@integration:Name` when a name repeats). |
| `ha:<device_id>` | An HA device by its registry id. This survives a rename, and is what the UI writes. |
| `proxmox:<host>` | A Proxmox node, guest or storage pool, by the name its metrics carry. |
| `@cabin:Name`, `ha:cabin:<id>`, `proxmox:cabin:<host>` | The same at a site other than the default. |

A `@Name` that names exactly one device is rewritten to its `ha:` id on the next run. A name several devices share
stays a name: it is a rule meant for all of them. When a device joins a thing because the names match, that join is
written into the model by id at once, so renaming either side later keeps it. "Split" in the UI undoes it.

## Keys

| Key | Shape | What it is |
|---|---|---|
| `things` | `[{id, label, area, kind, site, members}]` | Things you name: hardware HA doesn't know, or a thing several sources describe. `members` are references beyond the HA devices named like it. |
| `links` | `[[from, to, connection]]` | `from` connects up to `to`, by `connection` (`ethernet`, `wi-fi`, `coax`...). |
| `observers` | `[integration]` | Integrations that watch a host rather than connect it (Ping). |
| `integrations` | `{integration: [parent, connection]}` | Every device of an integration connects up the same way. `cabin:ecobee` is a rule for one site only. |
| `devices` | `{ref: [parent, connection]}` | One device's uplink. `[null, null]` means it has none of its own. |
| `via_conn` | `{integration: connection}` | What HA's "connected via" means for an integration (default `radio`). |
| `services` | `{parent, conn, runs_on, cloud}` | Where HA's service entries hang. `runs_on` integrations run on the parent; `cloud` ones also link to `cloud`. |
| `sites` | `{site: {label, ha}}` | Per site, the thing its Home Assistant is (where its services and unconnected devices hang). |
| `entities` | `{entity_id: ref}` | An HA entity on no device (a template or Ping sensor) attached to a thing. |
| `overrides` | `{ref: {name, kind, area, site}}` | What a thing is called and is, when not what HA or Proxmox says. |
| `topology` | `{ref: {x, y, w, h, status}}` | The thing's box on a topology diagram, in % of the panel, and the HA sensor that colors it. |
| `hide_integrations`, `hide_models` | `[name]` | Not things at all (HA's add-on store lists software as devices). |
| `aliases` | `[[ref, ref]]` | Accepted suggestions: one thing. |
| `not_aliases` | `[[ref, ref]]` | Rejected: never one thing, even when the names match. |

`kind` is one of `infrastructure`, `hub`, `device` or `service`. When it isn't set, Lattice works it out: model things
and anything in a link are infrastructure, a thing others reach by radio is a hub, an HA service entry is a service,
and the rest are devices.

## Editing by hand

Edit in the UI where you can: every change is validated, and one that would break the model is refused with the
reason. When you edit the file by hand, references that name nothing are listed on the Issues tab after the next run.
