# Getting started

Lattice is one Python service with no database of its own. Point it at a Home Assistant, open the page, and the map
fills in from HA's registries. Add Proxmox, more sites and publishing to InfluxDB when you need them.

```mermaid
flowchart LR
  T[HA token] --> L[lattice]
  C[config.yaml<br/>optional] --> L
  L --> D[(data_dir<br/>model.yaml, state)]
  L --> U[UI on :8095]
  L --> I[(InfluxDB<br/>optional)]
```

## First run in five minutes

1. Make a long-lived token for a Home Assistant **administrator** user. HA only lists its registries to admins;
   Lattice only sends read commands.
2. Install and start it with nothing but the environment:

    ```bash
    pip install "git+https://github.com/areed145/lattice"
    HA_URL=http://homeassistant.local:8123 HA_TOKEN=<token> LATTICE_DATA_DIR=./data lattice
    ```

3. Open `http://localhost:8095`. The status pills under the title say whether each source was read.
4. Work through the **Suggestions** tab: "Same thing" joins a pair, "Different" keeps it apart for good.
5. Add the hardware HA doesn't know about (the switch, the modem) with **New thing** on the **Things** tab, then
   link it up.

Everything you do in the UI lands in `./data/model.yaml`. See [the model](../how-it-works/model.md) for what it holds.

## Next

| Page | What's in it |
|---|---|
| [Install](install.md) | pip and systemd, Docker, upgrading, and a development setup |
| [Configuration](configuration.md) | The config file, every key, and running more than one site |
| [How it works](../how-it-works/index.md) | The read, resolve, pin, suggest and publish steps |
| [Reference](../reference/index.md) | The HTTP API and the measurements written to InfluxDB |
