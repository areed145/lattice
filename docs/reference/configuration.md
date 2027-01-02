# Configuration

Lattice reads a YAML file from `--config`, else `$LATTICE_CONFIG`, else `/etc/lattice/config.yaml`. Every key is
optional. A file that `--config` or `$LATTICE_CONFIG` names has to be there, or Lattice doesn't start. With neither set
and no file at the default path, Lattice runs from the environment alone. Secrets never go in it: each token is read from the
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
| `auth.protect_reads` | `true` with clients or `sign_in`, else `false` | `true`: reads need a token with read access to the namespace too. While it is `false`, Lattice's log names whoever reads without a token, once an hour each, so that you can give them one first. |
| `sign_in` | none | Let people in [by their own sign-in](#people-who-sign-in), beside the tokens. |
| `namespaces.<name>.ontology_file` | none | A YAML ontology kept in Git, applied to that namespace at start-up when it differs from the live one. |
| `relay.url` | none | A Relay node's HTTP API. When set, Lattice publishes its events on Relay; see [Events on Relay](#events-on-relay). |
| `relay.token_env` | `RELAY_TOKEN` | The environment variable holding Relay's token. |
| `relay.namespaces` | every namespace | The namespaces whose events are published. |
| `relay.every` | `2` | Seconds between passes. |
| `console.on` | `true` | Serve [the console in the browser](console.md#in-the-browser) at `/`. `false`: `/` goes to the page. |
| `console.sign_in` | `true` | Ask a browser for the admin token before the console opens, when there is one. `false`: anyone who can reach the port can read and decide in the console, while the API still asks for the token. `$LATTICE_CONSOLE_SIGN_IN` (`true` or `false`) wins over it. |
| `console.limit` | `8` | How many can be open at once. Each is a process of about 80 MB. |
| `ui.title` | `Lattice` | The page's name. |
| `ui.nav` | none | `[{label, url}]`: pills in the header for the places around Lattice. |
| `ui.default_namespace` | the first | The namespace the page opens on. |
| `ui.entity_links.<namespace>` | none | `{label, url}`: a link on each entity's page, with `{id}`, `{name}` and `{kind}` filled in. |

A bad config stops Lattice at start-up with every problem listed.

An empty token variable is the same as an unset one. With `auth.protect_reads: true` or any `auth.clients`, Lattice doesn't
start until at least one token has a value: the admin's or a client's. A client whose own variable is empty can't get in.
To run without a token on purpose, leave both out: a file with only `auth.token_env` runs open, and the start-up line says so.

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

## People who sign in

With `sign_in`, people open Lattice's page, and use its API, by their own sign-in. The gateway's door signs them in and passes their token on
([One sign-in for every name](https://areed145.github.io/relay/how-to/a-name-for-each-piece/#one-sign-in-for-every-name)), and Lattice checks it against the provider's published keys.

```yaml
sign_in:
  issuer: https://id.example.com
  audience: ["<the client id that Ops OS has there>"]
  roles:
    house: [edit]
```

| Key | Without it | Means |
|---|---|---|
| `issuer`, `audience` | It doesn't start | The OpenID Connect provider, and whose tokens count. In `audience`, `"${NAME}"` is read from the environment |
| `roles` | Everybody only reads | The groups whose people may change something, in every namespace: `edit` |
| `name_claim`, `roles_claim` | `preferred_username`, `groups` | Where the token says who it is, and their groups |
| `timeout` | `5` | Seconds to wait for the provider |

- Reads need a token or a sign-in from then on, and `protect_reads: false` beside it is an error. Give every service that reads one first.
- It needs one of the tokens above, which services and the terminal console go on with.
- Whoever signed in is only themselves: `by` can be left out, and has to be them when it is given.

## Without a config file

`OPS_OS_LINKS` in the environment says where a person opens each piece of Ops OS, such as `conn=:8110,relay=:8096`, for the
console's [`0` key](https://areed145.github.io/relay/reference/console/#going-to-another-piece). Give every piece the same value.

When no file is named and there is none at `/etc/lattice/config.yaml`, Lattice reads `LATTICE_DATA_DIR`, `PORT` and `LATTICE_TOKEN` from the environment and
uses the defaults for the rest.

## Events on Relay

In Ops OS, the other pieces keep their Lattice ids current by following Lattice's events on Relay. With `relay.url`
set, `lattice serve` sends each namespace's events through that Relay node's HTTP API, in order:

| Lattice | Kind on Relay | `entities` |
|---|---|---|
| mint | `lattice.entity.minted` | the new id |
| merge | `lattice.entity.merged` | the id merged away, then the one kept |
| split | `lattice.entity.split` | the id split, then the new ids |
| retire | `lattice.entity.retired` | the retired id |
| a review pair opens | `lattice.review.added` | both sides |
| a review pair closes | `lattice.review.closed` | both sides, with why |

The event and review tables are the outbox: an event is written in the same transaction as the change, and the
publisher remembers the last one sent per namespace (`relay_cursor`), so nothing is lost while Relay is down.
Delivery is at least once; each message carries its `namespace` and `seq`, so a consumer can drop a repeat. The
subject's site is the Relay node's (`lattice.lake.entity.merged`); the namespace is in the payload. The kinds'
schemas are in `kinds/lattice.yaml`; register them with `relay kinds --load kinds --push http://relay:8096`.

```yaml
relay:
  url: http://relay:8096
  token_env: RELAY_TOKEN
  namespaces: [home]
```
