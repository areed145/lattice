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
`LATTICE_CONSOLE_SIGN_IN=true` in `lake.env` to ask for it. Then load the house and switch Relay's lookup on, as in Relay's
[home deployment](https://areed145.github.io/relay/how-to/home-deployment/) page.

## Backups

`GET /api/ns/<ns>/export` returns everything in a namespace that matters: the ontology, records, relations,
decisions, overrides and the crosswalk from records to entity ids. `POST /api/ns/<ns>/import` loads it into an empty
namespace with the same ids. An import is all or nothing: if any part of it fails, the namespace is left empty and
the import can be retried. Copying `lattice.db` while the service is stopped works too.

## Upgrading

Install the new version into the same venv and restart the service. The database carries over.

The unit in `deploy/` names `/etc/lattice/config.yaml`, and a file that is named has to be there. If you never made one,
create an empty one before you restart, or take `LATTICE_CONFIG` out of the unit.

!!! warning "A bare `lattice` is now the console"
    `lattice` with no command used to run the service. It now opens the keyboard [console](../reference/console.md), so a unit
    file, container or script that starts the service must run `lattice serve`. The unit in `deploy/` and the
    Docker image already do. The one-shot review and browsing commands (`status`, `find`, `show`, `review`,
    `tui` and the rest) are tabs and keys in the console now; see [Command line](../reference/cli.md).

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
