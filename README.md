<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/lockup-dark.png">
    <img src="assets/lockup-light.png" alt="Lattice" width="330">
  </picture>
</p>

<p align="center">One answer to "which of these are the same thing, and how do they connect?"</p>

Lattice is a generic entity resolution and relationship service. Clients push **records** (what one source says
about one thing) and **relations** (how things connect) into a namespace. Lattice resolves the records into
**entities** with stable ids and serves the graph back over HTTP. It knows no domain: each namespace's **ontology**
says which identifiers match, which kinds and relation types exist, and which source wins. A customer register and an
asset register can sit side by side in one Lattice, each in its own namespace.

- **Resolves** records that share an `exact` identifier, refuses merges a `unique` one or a "different" decision
  forbids, and says why.
- **Keeps ids stable**: a cluster keeps the id most of its records had, merged ids point at the winner, and every
  mint, merge, split and retirement is an event.
- **Hosts relations**: typed, dated, with source and confidence, written against records, entities or identifiers
  and mapped to entities when read.
- **Picks golden values** by override, then source priority, then the newest record, and lists every conflict.
- **Suggests** pairs on `suggest` and `similar` identifiers, for a person or a client's own scorer to decide.

Connectors are not part of Lattice: they live with the project that needs them.

## The guiding principle

> **Lattice owns identity and relationships:** what things exist, which records are the same thing, and how they
> connect. **It owns nothing about what those things do over time.**

Everything built into Lattice respects that boundary. Readings, metrics, state, alerts and workflows belong to the
systems around it, which use Lattice's ids and events. See
[Principle and scope](docs/how-it-works/scope.md) for what's in and what's out.

## Quick start

```bash
pip install "git+https://github.com/areed145/lattice"
LATTICE_DATA_DIR=./data lattice serve &
python examples/demo.py http://localhost:8095      # a crm and a plant namespace
# open http://localhost:8095
lattice -n crm                                     # the console: settle suggested matches, browse, correct
```

```bash
curl -X POST localhost:8095/api/ns/demo/records -H 'Content-Type: application/json' \
  -d '{"source": "erp", "records": [{"key": "EQ-1", "kind": "pump", "identifiers": {"serial": "SN40123"}}]}'
curl 'localhost:8095/api/ns/demo/lookup?ref=serial=SN40123'
```

## Three use cases, tested

[`examples/usecases/`](examples/usecases/) holds three use cases with rich example data: the homelab (two houses),
Fuzer's asset register (matching, NER mentions and linking, the physical graph, maintenance) and a customer
register. `python examples/usecases/harness.py -v` runs all three through onboarding, discovery and review in one
Lattice and scores each step against the truth. See [the write-up](docs/workflows/use-cases.md).

## Docs

- [Overview](docs/index.md)
- [Getting started](docs/getting-started/index.md) · [Install](docs/getting-started/install.md) · [Configuration](docs/getting-started/configuration.md) · [The console](docs/getting-started/console.md) · [Command line](docs/getting-started/cli.md)
- [How it works](docs/how-it-works/index.md) · [The ontology](docs/how-it-works/ontology.md)
- [Three use cases, tested](docs/workflows/use-cases.md)
- [Writing a client](docs/clients/index.md) · [Homelab](docs/clients/homelab.md) · [Fuzer](docs/clients/fuzer.md)
- [HTTP API and Python client](docs/reference/api.md)

The styled site is at [areed145.github.io/lattice](https://areed145.github.io/lattice/). Run `mkdocs serve` to preview it locally.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,docs]"
pytest -q
```

Lattice began as the entity service in [areed145/homelab](https://github.com/areed145/homelab). Since 0.2 it knows no
domain.
