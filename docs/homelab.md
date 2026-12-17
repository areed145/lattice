# Moving homelab to Lattice

Lattice began as the entity service in [areed145/homelab](https://github.com/areed145/homelab) (`entities/`, CT 111,
port 8095). The plan is to run homelab on Lattice as its first real install. Nothing changes for Grafana or the
digest: the measurements, fields and ids Lattice writes are the ones the entity service wrote.

## The config that matches today's service

```yaml
default_site: lake
sites:
  lake:
    label: Lake
    home_assistant: {url: http://192.168.4.20, token_env: HA_TOKEN, link: https://ha.kk6gpv.net}
    proxmox: {bucket: proxmox, link: https://192.168.4.177:8006}
  hewie:
    label: Hewie
    home_assistant: {url: http://192.168.20.31, token_env: HEWIE_HA_TOKEN}
    proxmox: {bucket: proxmox_hewie, link: https://192.168.20.21:8006}
influxdb: {url: http://192.168.4.22:8086, org: home, token_env: INFLUX_TOKEN, bucket: homeassistant}
data_dir: /var/lib/entities
ui:
  title: Entity
  nav:
    - {label: Coconut Barometer, url: https://www.kk6gpv.net/}
    - {label: Grafana, url: https://grafana.kk6gpv.net/}
    - {label: HA, url: https://ha.kk6gpv.net/}
  thing_link: https://grafana.kk6gpv.net/d/device/device?var-device={label}
  thing_link_label: Device page in Grafana
```

With `default_site: lake`, every reference in homelab's `entities/model.yaml` keeps its meaning (Lake's carry no
site, Hewie's carry `hewie:`), and the existing `/etc/entities.env` works as it is, since the `token_env` names match.
Pointing `data_dir` at `/var/lib/entities` keeps the live model, the entity id ledger and the name memory.

## Steps

1. Install Lattice on CT 111 into `/opt/lattice/venv`, with the config above.
2. Stop `entities`, start `lattice` on the same port. Check the status pills and that Grafana's Device map still reads.
3. Point `homelab-sync` at Lattice: install a pinned version instead of copying `entities/*.py`, and keep shipping
   `entities/model.yaml` as the seed.
4. Keep the hourly model sync (`entities-sync.yml`), reading `/api/model.yaml` as before.
5. Remove the service code from homelab's `entities/`, leaving the model, config and docs.

## What changed on the way

- The house names, IP addresses and links are config, not code. Without the config above the page would show one
  site called "home".
- The edit header is `X-Lattice: 1` (was `X-Entities: 1`). Only the page sends it.
- The page reads its links from the config: `ui.nav`, `ui.thing_link`, and each site's `link`s.
- It installs as a package with a `lattice` command, instead of `python app.py`.
