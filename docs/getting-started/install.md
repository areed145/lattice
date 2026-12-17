# Install

Lattice is a single Python service (Starlette and Uvicorn) with no database of its own: the model is a YAML file and
its state is a JSON file, both in its data directory. It needs Python 3.11 or newer.

## What it needs

| For | You need |
|---|---|
| Home Assistant | A long-lived token for a dedicated **administrator** user. HA only lists its registries to admins; Lattice only sends read commands. |
| Proxmox (optional) | Proxmox writing metrics to InfluxDB (Datacenter → Metric Server → InfluxDB). Lattice needs no Proxmox API token. |
| Publishing (optional) | An InfluxDB 2 token with Read on each Proxmox bucket and Write on the bucket the graph goes to. |

Lattice has no login of its own. Run it on a private network, a tailnet, or behind an access proxy such as
Cloudflare Access. Changes are only accepted from its own page (see [the API](../reference/api.md#edits)).

## With pip and systemd

```bash
sudo useradd --system --home /var/lib/lattice lattice
sudo mkdir -p /opt/lattice /etc/lattice /var/lib/lattice/seed
sudo python3 -m venv /opt/lattice/venv
sudo /opt/lattice/venv/bin/pip install "git+https://github.com/areed145/lattice"

sudo cp examples/config.yaml /etc/lattice/config.yaml          # then edit it
sudo cp deploy/lattice.env.example /etc/lattice/lattice.env      # then paste the tokens in
sudo chown root:lattice /etc/lattice/lattice.env && sudo chmod 640 /etc/lattice/lattice.env
sudo cp examples/model.yaml /var/lib/lattice/seed/model.yaml     # optional starting model
sudo chown -R lattice:lattice /var/lib/lattice

sudo cp deploy/lattice.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now lattice
```

Open `http://<host>:8095`. The status pills under the title say whether each source was read.

## With Docker

```bash
docker build -t lattice .
docker run -d --name lattice -p 8095:8095 \
  -v $PWD/config.yaml:/etc/lattice/config.yaml:ro \
  -v lattice-data:/var/lib/lattice \
  --env-file lattice.env \
  lattice
```

## Without a config file

For one site and nothing else, the environment is enough:

```bash
HA_URL=http://homeassistant.local:8123 HA_TOKEN=... LATTICE_DATA_DIR=./data lattice
```

## Upgrading

Install the new version into the same venv and restart the service. The model and state in the data directory
carry over.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,docs]"
pytest -q              # the resolver, config and app tests
mkdocs serve           # these docs at http://127.0.0.1:8000
```
