# Install

Lattice is a single Python service (Starlette and Uvicorn) that keeps everything in one SQLite file in its data
directory. It needs Python 3.11 or newer, and nothing else to run.

## Who may write

Set `LATTICE_TOKEN` (or the variable `auth.token_env` names) and every write needs
`Authorization: Bearer <token>`; with `auth.protect_reads: true`, reads do too. When one Lattice serves several
projects, give each its own token scoped to its namespaces (`auth.clients`, see
[Configuration](../reference/configuration.md#one-lattice-several-projects)). Without any token, anyone who can reach the port can
write, unless the config sets `protect_reads: true` or lists clients: then Lattice doesn't start until one of its tokens has a
value. Either way, a write's body must be JSON or YAML, so a form on another site can't post to it. Run
it on a private network, a tailnet, or behind an access proxy.

## With pip and systemd

```bash
sudo useradd --system --home /var/lib/lattice lattice
sudo mkdir -p /opt/lattice /etc/lattice /var/lib/lattice
sudo python3 -m venv /opt/lattice/venv
sudo /opt/lattice/venv/bin/pip install "git+https://github.com/areed145/lattice"

sudo cp examples/config.yaml /etc/lattice/config.yaml        # then edit it
echo "LATTICE_TOKEN=$(openssl rand -hex 24)" | sudo tee /etc/lattice/lattice.env
sudo chown root:lattice /etc/lattice/lattice.env && sudo chmod 640 /etc/lattice/lattice.env
sudo chown -R lattice:lattice /var/lib/lattice

sudo cp deploy/lattice.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now lattice
```

Open `http://<host>:8095` for [the console](../reference/console.md#in-the-browser), or `/web` for the page.

## With Docker

```bash
docker build -t lattice .
docker run -d --name lattice -p 8095:8095 \
  -v $PWD/config.yaml:/etc/lattice/config.yaml:ro \
  -v lattice-data:/var/lib/lattice \
  -e LATTICE_CONFIG=/etc/lattice/config.yaml \
  -e LATTICE_TOKEN=... \
  lattice
```

`LATTICE_CONFIG` makes the file required: if it isn't mounted there, Lattice doesn't start. To run without a file, leave
out that line and the one that mounts it.

## Beside a Relay hub

`deploy/docker-compose.lake.yml` runs Lattice on the Relay hub's Docker network, as at the lake house. Relay then finds
it at `http://lattice:8095` and puts Lattice ids on its messages, and Lattice publishes its events at
`http://relay:8096`. Start the hub first, because it makes the network.

```bash
cd deploy
cp lake.env.example lake.env        # LATTICE_TOKEN, and the hub's RELAY_TOKEN
docker compose -f docker-compose.lake.yml --env-file lake.env up -d
```

Compose stops with an error while `LATTICE_TOKEN` is blank or missing, or when a command leaves out `--env-file lake.env`. A
`LATTICE_TOKEN` exported in your shell wins over the one in `lake.env`.

The network is `deploy_default` unless `RELAY_NETWORK` in `lake.env` names another. Settings are in
`deploy/lattice.lake.yaml`. The console there opens without a token, since the house's network is private; set
`LATTICE_CONSOLE_SIGN_IN=true` in `lake.env` to ask for it. `LATTICE_HEWIE_TOKEN` in `lake.env` is a second token, which can
write to the `home` namespace only: the other house loads its Home Assistant registry with it.
`LATTICE_DOSSIER_TOKEN` is Dossier's, for the namespaces whose documents it reads: add one to `auth.clients` in `lattice.lake.yaml` when it gets another. Then load the house and switch Relay's lookup on, as in Relay's
[home deployment](https://areed145.github.io/relay/how-to/home-deployment/) page.

## Backups

`GET /api/ns/<ns>/export` returns everything in a namespace that matters: the ontology, records, relations,
decisions, overrides and the crosswalk from records to entity ids. `POST /api/ns/<ns>/import` loads it into an empty
namespace with the same ids. An import is all or nothing: if any part of it fails, the namespace is left empty and
the import can be retried. Copying `lattice.db` while the service is stopped works too.

## Upgrading

The database carries over. Back it up, and try the new version on a copy, before you put it to use.

1. **Back up.** Stop the service and copy `lattice.db` from the data directory, with `lattice.db-wal` and `lattice.db-shm`
   if they are there. Then start the service again.

    ```bash
    docker compose -f docker-compose.lake.yml --env-file lake.env stop lattice
    docker compose -f docker-compose.lake.yml --env-file lake.env cp lattice:/var/lib/lattice ~/lattice-backup-1
    docker compose -f docker-compose.lake.yml --env-file lake.env start lattice
    ```

    Use a new name for each backup. Copying to a folder that is already there puts the new copy inside the old one.

2. **Try the new version on a second copy**, under a new name too, with Lattice installed in a venv of its own. Run it without your config file, so that
   the copy doesn't publish on Relay, and on another port:

    ```bash
    cp -r ~/lattice-backup-1 ~/lattice-trial-1 && touch ~/lattice-trial-1/empty.yaml
    LATTICE_CONFIG=~/lattice-trial-1/empty.yaml LATTICE_DATA_DIR=~/lattice-trial-1 PORT=8195 LATTICE_TOKEN=trial lattice serve
    ```

    In another terminal, resolve a namespace whole (`home` at the lake). `changed` should be 0:

    ```bash
    curl -X POST -H "Authorization: Bearer trial" http://127.0.0.1:8195/api/ns/home/resolve
    ```

3. **Upgrade.** Install the new version into the service's venv and restart it. With Compose, check the new version out
   and build it:

    ```bash
    docker compose -f docker-compose.lake.yml --env-file lake.env up -d --build
    ```

### Going back

Install the earlier version again and restart, or check it out and run the same `up -d --build`. It opens the same
database, and what was decided before the upgrade holds.

**From a version with one-undo splits, first undo every split made since the upgrade**, on the console's History tab or
the page. An earlier version reads such a split as separate decisions, and can let the rest of that thing fall apart.
[Decision 1](../explanation/decisions/0001-a-split-is-one-decision.md) says why.

Restoring the backup is the other way back, and loses everything written since. Stop the service, remove `lattice.db`,
`lattice.db-wal` and `lattice.db-shm` from the data directory, copy the backup's in, give them to the user the
service runs as, and start the earlier version. With Compose, from a checkout of the earlier version:

```bash
docker compose -f docker-compose.lake.yml --env-file lake.env stop lattice
docker compose -f docker-compose.lake.yml --env-file lake.env run --rm --no-deps --user root \
  -v ~/lattice-backup-1:/backup:ro lattice \
  sh -c 'test -f /backup/lattice.db && rm -f /var/lib/lattice/lattice.db* && cp /backup/lattice.db* /var/lib/lattice/ && chown lattice /var/lib/lattice/lattice.db*'
docker compose -f docker-compose.lake.yml --env-file lake.env up -d --build
```

### Notes for particular versions

The unit in `deploy/` names `/etc/lattice/config.yaml`, and a file that is named has to be there. If you never made one,
create an empty one before you restart, or take `LATTICE_CONFIG` out of the unit.

!!! warning "A bare `lattice` is now the console"
    `lattice` with no command used to run the service. It now opens the keyboard [console](../reference/console.md), so a unit
    file, container or script that starts the service must run `lattice serve`. The unit in `deploy/` and the
    Docker image already do. The one-shot review and browsing commands (`status`, `find`, `show`, `review`,
    `tui` and the rest) are tabs and keys in the console now; see [Command line](../reference/cli.md).

!!! warning "`hand` is Lattice's own source"
    What people add by hand is kept as records and relations of the source `hand`, and a full load under that name is
    refused. If one of yours does, rename it before you upgrade.

!!! warning "From 0.1"
    0.1 read its sources itself and kept a `model.yaml`. 0.2 reads nothing: clients push. Its data doesn't carry
    over; a client's connector rebuilds it with its first sync. See [Clients](clients/index.md).

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,docs]"
pytest -q              # engine, store, API and client tests
mkdocs serve           # these docs at http://127.0.0.1:8000
```
