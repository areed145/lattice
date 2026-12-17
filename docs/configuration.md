# Configuration

Lattice reads a YAML file from `$LATTICE_CONFIG` (default `/etc/lattice/config.yaml`). Secrets never go in it: each
token is read from the environment variable that `token_env` names. A complete example is
[`examples/config.yaml`](https://github.com/areed145/lattice/blob/main/examples/config.yaml).

```yaml
default_site: home
sites:
  home:
    label: Home
    home_assistant: {url: http://192.0.2.20:8123, token_env: HOME_HA_TOKEN, link: https://ha.example.net}
    proxmox: {bucket: proxmox, link: https://192.0.2.10:8006}
influxdb: {url: http://192.0.2.22:8086, org: home, token_env: INFLUX_TOKEN, bucket: homeassistant}
ui:
  title: Lattice
  nav: [{label: Grafana, url: https://grafana.example.net}]
  thing_link: https://grafana.example.net/d/device/device?var-device={label}
```

## Keys

| Key | Default | What it is |
|---|---|---|
| `default_site` | the first site | The site a reference without one means. |
| `sites.<key>` | | A place Lattice reads. The key is lowercase letters, digits or `_`, and can't be `shared`. |
| `sites.<key>.label` | the key, title-cased | What the page calls it. |
| `sites.<key>.home_assistant.url` | | Where Lattice reads HA from, over its WebSocket API. |
| `sites.<key>.home_assistant.token_env` | `<KEY>_HA_TOKEN` | The environment variable holding that HA's token. |
| `sites.<key>.home_assistant.link` | `url` | Where the page links to for HA, when people reach it at another address. |
| `sites.<key>.proxmox.bucket` | none | The InfluxDB bucket Proxmox writes this site's metrics to. |
| `sites.<key>.proxmox.link` | none | This site's Proxmox web UI, for links from a guest. |
| `influxdb.url`, `.org` | | InfluxDB 2. |
| `influxdb.token_env` | `INFLUX_TOKEN` | The environment variable holding the token. |
| `influxdb.bucket` | none | Where the graph is written. Leave it out to not publish. |
| `ui.title` | `Lattice` | The page's name. |
| `ui.nav` | none | `[{label, url}]`: pills in the header for the places around Lattice. |
| `ui.thing_link` | none | A page for each thing elsewhere, with `{label}` or `{id}` filled in. |
| `ui.thing_link_label` | `Dashboard` | That link's text. |
| `data_dir` | `/var/lib/lattice` | The live model, its seed and the state. `$LATTICE_DATA_DIR` sets it too. |
| `port` | `8095` | `$PORT` sets it too. `$LATTICE_HOST` sets the address (default all). |
| `refresh_seconds` | `600` | How often the sources are read. Every edit also re-resolves at once. |

A bad config stops Lattice at start-up with every problem listed.

## Without a config file

When the file doesn't exist, Lattice runs one site from the environment alone: `HA_URL`, `HA_TOKEN`, `LATTICE_SITE`
(the site's key, default `home`), `PROXMOX_BUCKET`, `INFLUX_URL`, `INFLUX_ORG`, `INFLUX_TOKEN` and `INFLUX_BUCKET`.

## Sites

Each site has its own Home Assistant and, optionally, its own Proxmox bucket. A thing belongs to one site, or to
`shared` when it is in none (the internet, a tailnet, cloud services). With more than one site:

- Another site's references carry it: `ha:cabin:<id>`, `proxmox:cabin:<host>`, `@cabin:Name`. The default site's
  don't, so a model written for one site keeps its meaning when a second is added.
- Names only join things within one site. Both sites can have a "Living Room".
- A rule only applies to a site's devices when what it points to is in that site or shared.
- Entities are keyed by site too: the default site's `sensor.x` stays `sensor.x`, the cabin's is `cabin:sensor.x`.
- The Map and Things tabs get a site filter.

When the sites are on different networks, Lattice needs a route to each Home Assistant, for example through a
Tailscale subnet router.
