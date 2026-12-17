<div class="hero" markdown>

![Lattice logo](assets/logo/mark-dark.svg#only-dark){ .hero-logo }
![Lattice logo](assets/logo/mark-light.svg#only-light){ .hero-logo }

# Lattice

<p class="hero-tag">One answer to "which of these are the same thing, and how do they connect?"</p>

</div>

A homelab describes the same hardware many times over. Home Assistant has a device for the router's integration,
another for its Ping check and a third from the HomeKit bridge. Proxmox has the VM that Home Assistant runs in. The
switch and the fiber modem aren't in either. Every dashboard that wants a map of the network ends up writing its own
rules to stitch these together, and the rules drift apart.

Lattice keeps those rules in one place. It reads Home Assistant's registries and Proxmox's guests, resolves them
into **things** and **connections** using a small model you edit in its UI, and publishes the result to InfluxDB (for
Grafana) and as JSON (for anything else).

<div class="grid cards" markdown>

-   :material-vector-link: **Resolves**

    ---

    Devices with the same name, MAC address or IP are one thing. Model things take the HA devices and Proxmox
    guests named like them, accepted aliases join anything else, and a "Different" pair is never joined.

    [How it works](how-it-works/index.md#2-resolve)

-   :material-lan-connect: **Connects**

    ---

    Each thing gets an uplink: a link in the model, a per-device or per-integration rule, Home Assistant's
    "connected via", or the Home Assistant that reads it. Proxmox guests run on their node.

    [The model](how-it-works/model.md)

-   :material-lightbulb-on-outline: **Suggests**

    ---

    Pairs that look like one thing (same MAC, same IP, near-identical names) show up for a one-click "Same thing"
    or "Different".

    [Suggestions](how-it-works/index.md#4-suggest)

-   :material-history: **Remembers**

    ---

    Every entity id each HA entity has had, so a renamed entity's history in InfluxDB reads as one. Names are
    pinned to registry ids, so a rename in HA can't break the model.

    [Pinning](how-it-works/index.md#3-pin)

-   :material-home-group: **Spans sites**

    ---

    Several houses, or a house and an office, in one graph, each with its own Home Assistant and Proxmox. Names
    only join things within one site.

    [Sites](getting-started/configuration.md#sites)

-   :material-console: **Run it**

    ---

    Install with pip and systemd or Docker, point it at Home Assistant, and open the map.

    [Getting started](getting-started/index.md) · [Configuration](getting-started/configuration.md)

</div>

## From registries to one graph

```mermaid
flowchart LR
  subgraph Sources[Per site]
    HA[Home Assistant<br/>device, entity, area<br/>and floor registries]
    PX[Proxmox metrics<br/>in InfluxDB]
  end
  M[model.yaml<br/>edited in the UI] --> R
  Sources --> R[Resolve<br/>things and uplinks]
  R --> S[Suggest<br/>likely pairs]
  S --> UI[Lattice UI]
  R --> UI
  R --> P[Publish]
  P --> I[(InfluxDB<br/>er_node, er_edge, er_member)]
  I --> G[Grafana]
  R --> J[/api/graph/]
```

1. **Read.** Each site's Home Assistant over its WebSocket API, and Proxmox's guests from the metrics it already
   writes to InfluxDB.
2. **Resolve.** Group references into things, then give each thing its uplink, first match wins.
3. **Suggest.** List pairs that look like one thing, for you to accept or reject in the UI.
4. **Publish.** Write the whole graph to InfluxDB as one snapshot, and serve it as JSON.

!!! note "Where it came from"
    Lattice began as the entity service in [areed145/homelab](https://github.com/areed145/homelab), where it maps
    two houses. [Moving homelab to Lattice](homelab.md) is the plan for running homelab on this package.
