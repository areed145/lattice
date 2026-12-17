# Lattice

<div class="hero" markdown>
![](assets/logo.svg)

One answer to "which of these are the same thing, and how do they connect?"
</div>

A homelab describes the same hardware many times over. Home Assistant has a device for the router's integration,
another for its Ping check and a third from the HomeKit bridge. Proxmox has the VM that Home Assistant runs in. The
switch and the fiber modem aren't in either. Every dashboard that wants a map of the network ends up writing its own
rules to stitch these together, and the rules drift apart.

Lattice keeps those rules in one place. It reads Home Assistant's registries and Proxmox's guests, resolves them
into **things** and **connections** using a small model you edit in its UI, and publishes the result to InfluxDB (for
Grafana) and as JSON (for anything else).

## What it does

- **Resolves.** Devices with the same name, MAC address or IP are one thing. Model things take the HA devices and
  Proxmox guests named like them. Accepted aliases join anything else, and a "Different" pair is never joined.
- **Connects.** Each thing gets an uplink: from a link in the model, a per-device or per-integration rule, Home
  Assistant's "connected via", or a fallback to the Home Assistant that reads it. Proxmox guests run on their node.
- **Suggests.** Pairs that look like one thing (same MAC, same IP, near-identical names) show up for a one-click
  "Same thing" or "Different".
- **Remembers.** Every entity id each HA entity has had, so a renamed entity's history in InfluxDB can be read as one.
  References by name are pinned to registry ids, so a rename in HA can't break the model.
- **Spans sites.** Several houses (or a house and an office) in one graph, each with its own Home Assistant and
  Proxmox. Names only join things within one site.

## Where to go next

- [Install](install.md) it with pip and systemd, or Docker.
- [Configure](configuration.md) your sites, InfluxDB and the page's links.
- Learn [the model](model.md), the YAML the UI edits.
- Read [how it works](how-it-works.md), step by step.
- Build dashboards from [the data in InfluxDB](influxdb.md) or the [HTTP API](api.md).
