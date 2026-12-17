# Configuration

Lattice reads a YAML file from `$LATTICE_CONFIG` (default `/etc/lattice/config.yaml`). Every key is optional, and
without the file Lattice runs from the environment alone. Secrets never go in it: the API token is read from the
environment variable `auth.token_env` names. A complete example is
[`examples/config.yaml`](https://github.com/areed145/lattice/blob/main/examples/config.yaml).

Nothing in the config is about a domain. Namespaces and their ontologies come from clients, or from ontology files
listed here.

```yaml
auth:
  token_env: LATTICE_TOKEN
namespaces:
  homelab: {ontology_file: /etc/lattice/homelab.yaml}
ui:
  title: Lattice
  default_namespace: homelab
  nav: [{label: Grafana, url: https://grafana.example.net}]
  entity_links:
    homelab: {label: Device page in Grafana, url: "https://grafana.example.net/d/device/device?var-device={name}"}
```

## Keys

| Key | Default | What it is |
|---|---|---|
| `data_dir` | `/var/lib/lattice` | Where `lattice.db` lives. `$LATTICE_DATA_DIR` sets it too. |
| `host` | `0.0.0.0` | The address to listen on. |
| `port` | `8095` | `$PORT` sets it too. |
| `auth.token_env` | `LATTICE_TOKEN` | The environment variable holding the API token. Unset or empty: no token. |
| `auth.protect_reads` | `false` | `true`: reads need the token as well as writes. |
| `namespaces.<name>.ontology_file` | none | A YAML ontology kept in Git, applied to that namespace at start-up when it differs from the live one. |
| `ui.title` | `Lattice` | The page's name. |
| `ui.nav` | none | `[{label, url}]`: pills in the header for the places around Lattice. |
| `ui.default_namespace` | the first | The namespace the page opens on. |
| `ui.entity_links.<namespace>` | none | `{label, url}`: a link on each entity's page, with `{id}`, `{name}` and `{kind}` filled in. |

A bad config stops Lattice at start-up with every problem listed.

## Without a config file

When the file doesn't exist, Lattice reads `LATTICE_DATA_DIR`, `PORT` and `LATTICE_TOKEN` from the environment and
uses the defaults for the rest.
