# Operations

Running Lattice for real: where it lives, who may write to it, how to keep its data safe and what to expect as it
grows. Lattice is one Python process and one SQLite file, so most of this is short.

## Deployment

Lattice runs under systemd from a virtualenv, or in Docker. Both are in [Install](../getting-started/install.md):

- [With pip and systemd](../getting-started/install.md#with-pip-and-systemd): a `lattice` system user, the config in
  `/etc/lattice/`, data in `/var/lib/lattice`, and the unit file from
  [`deploy/lattice.service`](https://github.com/areed145/lattice/blob/HEAD/deploy/lattice.service).
- [With Docker](../getting-started/install.md#with-docker): the repository's `Dockerfile`, with the config mounted
  read-only and the data directory on a volume.

It listens on port 8095 unless `port` or `$PORT` says otherwise. Keep it on a private network, a tailnet or behind
an access proxy: the page and the API share the one port.

## Tokens and access

| Token | Reaches | Set with |
|---|---|---|
| Admin | Every namespace, read and write | `auth.token_env` (default `LATTICE_TOKEN`) |
| Client | Only the namespaces listed for it, `write` or `read` | `auth.clients.<name>` |
| None | Anyone who can reach the port can write | Leave both unset |

Tokens are read from the environment, never from the config file. With systemd they sit together in
`/etc/lattice/lattice.env`, readable by root and the `lattice` group only. See
[Who may write](../getting-started/install.md#who-may-write).

## Several projects on one Lattice

One instance can serve unrelated projects, each with its own namespaces and its own client token, so one project's
sync can't change another's data. Once any client is listed, reads need a token too. The setup is in
[One Lattice, several projects](../getting-started/configuration.md#one-lattice-several-projects).

## Backup and restore

- **Per namespace:** `GET /api/ns/<ns>/export` returns the ontology, records, relations, decisions, overrides and
  the crosswalk to entity ids. `POST /api/ns/<ns>/import` loads it into an empty namespace with the same ids,
  all or nothing.
- **Whole instance:** copy `lattice.db` from the data directory while the service is stopped.

Decisions and overrides are the part a sync can't rebuild, so they are the part worth backing up. See
[Backups](../getting-started/install.md#backups).

## Upgrades

Install the new version into the same virtualenv (or rebuild the image) and restart. The database carries over.
See [Upgrading](../getting-started/install.md#upgrading).

## Performance

- One process serves the page and the API. API requests run one at a time in a worker thread, so a long request
  never stops the server: the page, `/healthz` (which checks the database on a connection of its own) and new
  connections are answered while it runs.
- A write that changes records, decisions or overrides resolves, before it answers, only what it could have moved
  (see [Resolution](../how-it-works/index.md#resolution)). At 60,000 records with a `similar` scheme, a one-record write or a
  decision takes a few milliseconds, where it used to take about 9 s.
- The whole namespace is resolved after an ontology change, with probabilistic scoring, and on
  `POST /api/ns/<ns>/resolve`. Those cost time in line with the namespace's size. What each write touched is kept in
  the database with the write, so a restart doesn't force one.
- `similar` identifiers compare every pair of values, with filters that can't miss a close one. Values that are
  mostly alike (`unit 10432 line 7`, `unit 10433 line 7` and so on) defeat the filters and make many pairs; use
  `suggest` with a normalizer, or `exact`, for codes like those.

Prefer one full sync per source (`replace: true`) on a schedule over many small writes: each sync resolves once.
