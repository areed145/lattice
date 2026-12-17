# Command line

`lattice` starts the service. There are no subcommands: everything else goes through the
[HTTP API](../reference/api.md) or the page.

```bash
LATTICE_DATA_DIR=./data lattice
```

In a terminal it opens with a banner, then logs one line saying where it listens and where its data is:

![The lattice banner: a truss L in box characters beside LATTICE in figlet letters, shading from steel to violet](../assets/cli/banner.svg)

The truss and the lettering step down the logo's steel-to-violet ramp, one shade per line. The corner node is the
strongest color.

!!! note "Logs stay clean"
    The banner is printed only when standard output is a terminal, so systemd, Docker and other log collectors get
    just the log lines. `NO_COLOR` turns the colors off in a terminal.

!!! warning "No token, open writes"
    Without `$LATTICE_TOKEN`, the start-up line says so: anyone who can reach the port can write. Set a token
    before Lattice listens anywhere but your own machine. See [Configuration](configuration.md).

| Setting | Environment | Default |
|---|---|---|
| Config file | `LATTICE_CONFIG` | `/etc/lattice/config.yaml` |
| Data directory | `LATTICE_DATA_DIR` | `/var/lib/lattice` |
| Port | `PORT` | `8095` |
| API token | `LATTICE_TOKEN` (or the name in `auth.token_env`) | none |
