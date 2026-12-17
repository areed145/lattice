# Configuration

Lattice reads a YAML file from `$LATTICE_CONFIG` (default `/etc/lattice/config.yaml`). Every key is optional, and
without the file Lattice runs from the environment alone. Secrets never go in it: each token is read from the
environment variable its `token_env` names. A complete example is
[`examples/config.yaml`](https://github.com/areed145/lattice/blob/HEAD/examples/config.yaml).

Nothing in the config is about a domain. Namespaces and their ontologies come from clients, or from ontology files
listed here.

```yaml
auth:
  token_env: LATTICE_TOKEN
  clients:
    crm_sync: {token_env: LATTICE_CRM_TOKEN, namespaces: [crm]}
namespaces:
  crm: {ontology_file: /etc/lattice/crm.yaml}
ui:
  title: Lattice
  default_namespace: crm
  nav: [{label: Grafana, url: https://grafana.example.net}]
  entity_links:
    crm: {label: Customer dashboard, url: "https://grafana.example.net/d/customer/customer?var-id={id}"}
```

## Keys

| Key | Default | What it is |
|---|---|---|
| `data_dir` | `/var/lib/lattice` | Where `lattice.db` lives. `$LATTICE_DATA_DIR` sets it too. |
| `host` | `0.0.0.0` | The address to listen on. |
| `port` | `8095` | `$PORT` sets it too. |
| `auth.token_env` | `LATTICE_TOKEN` | The environment variable holding the admin token: every namespace, read and write. Unset or empty: no admin token. |
| `auth.clients.<name>` | none | One project's token. See [one Lattice, several projects](#one-lattice-several-projects). |
| `auth.clients.<name>.token_env` | `LATTICE_<NAME>_TOKEN` | The environment variable holding that project's token. |
| `auth.clients.<name>.namespaces` | | The namespaces it reaches: names, or patterns such as `plant-*`. A client may create a namespace that matches. |
| `auth.clients.<name>.access` | `write` | `write` (records, relations, decisions, overrides, the ontology) or `read`. |
| `auth.protect_reads` | `true` with clients, else `false` | `true`: reads need a token with read access to the namespace too. |
| `namespaces.<name>.ontology_file` | none | A YAML ontology kept in Git, applied to that namespace at start-up when it differs from the live one. |
| `ui.title` | `Lattice` | The page's name. |
| `ui.nav` | none | `[{label, url}]`: pills in the header for the places around Lattice. |
| `ui.default_namespace` | the first | The namespace the page opens on. |
| `ui.entity_links.<namespace>` | none | `{label, url}`: a link on each entity's page, with `{id}`, `{name}` and `{kind}` filled in. |

A bad config stops Lattice at start-up with every problem listed.

## One Lattice, several projects

One instance can serve several unrelated projects. Give each its own namespaces and its own token:

```yaml
auth:
  token_env: LATTICE_TOKEN                     # you: every namespace
  clients:
    crm_sync:       {token_env: LATTICE_CRM_TOKEN, namespaces: [crm]}
    asset_register: {token_env: LATTICE_ASSETS_TOKEN, namespaces: [plant, "plant-*"]}
    dashboards:     {token_env: LATTICE_DASHBOARDS_TOKEN, namespaces: [crm, plant], access: read}
```

- A client's token reaches only its namespaces. Anything else answers 403, so a bug in one project's sync can't
  change or wipe another's data.
- Once clients are listed, reads need a token too (set `protect_reads: false` to open them). `GET /api/` lists only
  the namespaces the caller's token can read, and the page shows only those.
- The admin token reaches everything. Keep it for people and for setup, and give each sync job its client token.
- Each token is read from the environment, so they sit together in `/etc/lattice/lattice.env`. A config that gives
  two clients the same variable is refused.

In the page, **Use a token** in the header keeps a token in that browser; **Forget token** removes it.

## Without a config file

When the file doesn't exist, Lattice reads `LATTICE_DATA_DIR`, `PORT` and `LATTICE_TOKEN` from the environment and
uses the defaults for the rest.
