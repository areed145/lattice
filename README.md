<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/lockup-dark.png">
    <img src="assets/lockup-light.png" alt="Lattice" width="330">
  </picture>
</p>

<p align="center">One answer to "which of these are the same thing, and how do they connect?"</p>

Lattice reads Home Assistant's device registry and Proxmox's guests, resolves them into **things** and
**connections** with a small model you edit in its UI, and publishes the result to InfluxDB for Grafana and as JSON
for anything else. The router's integration, its Ping check and its HomeKit accessory become one thing; the switch
and the modem that HA has never heard of are in the map too; and every dashboard reads the same answer.

- **Resolves** by name, MAC and IP, with aliases you accept and pairs you reject.
- **Connects** each thing to what it hangs off: model links, per-integration rules, HA's "connected via".
- **Suggests** pairs that look like one thing, for one click.
- **Remembers** every id an entity has had, so renamed entities keep their history.
- **Spans sites**: several houses, each with its own Home Assistant and Proxmox, in one graph.

## Quick start

```bash
pip install "git+https://github.com/areed145/lattice"
HA_URL=http://homeassistant.local:8123 HA_TOKEN=<admin user's long-lived token> LATTICE_DATA_DIR=./data lattice
# open http://localhost:8095
```

For more than one site, Proxmox, publishing to InfluxDB, systemd and Docker, see the docs.

## Docs

- [Overview](docs/index.md)
- [Getting started](docs/getting-started/index.md)
- [Install](docs/getting-started/install.md)
- [Configuration](docs/getting-started/configuration.md)
- [The model](docs/how-it-works/model.md)
- [How it works](docs/how-it-works/index.md)
- [Data in InfluxDB](docs/reference/influxdb.md)
- [HTTP API](docs/reference/api.md)
- [Moving homelab to Lattice](docs/homelab.md)

The styled site is at [areed145.github.io/lattice](https://areed145.github.io/lattice/). Run `mkdocs serve` to preview it locally.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,docs]"
pytest -q
```

Lattice began as the entity service in [areed145/homelab](https://github.com/areed145/homelab).
