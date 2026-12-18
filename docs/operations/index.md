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

- One process serves the page and the API. SQLite runs in WAL mode, so reads don't wait on a write.
- Writes are serialized by one lock across all namespaces. A write that changes records, decisions or overrides
  resolves its namespace again before it answers.
- Lookups by record, id or identifier are cached per namespace until the next write that moves things.
- A resolve covers one namespace, so its cost grows with that namespace, not with the whole instance.

Prefer one full sync per source (`replace: true`) on a schedule over many small writes: each write that changes
records costs a resolve.
