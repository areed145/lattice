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
[Principle and scope](docs/explanation/scope.md) for what's in and what's out.

## Part of Ops OS

Lattice is one of the seven pieces of **Ops OS**, a small operating system of services where each piece owns one
question:

| Piece | Owns |
|---|---|
| **Lattice** (this one) | What things exist, which records are the same thing, and how they connect |
| [Relay](https://areed145.github.io/relay/) | How the pieces reach each other: events on NATS, requests over HTTP |
| [Sigint](https://areed145.github.io/sigint/) | What's normal, what changed, why, and what comes next |
| [Dispatch](https://areed145.github.io/dispatch/) | Who does what about it, and by when |
| [Helm](https://areed145.github.io/helm/) | Changing the world safely, with approvals, interlocks, limits and a record of every command |
| [Seer](https://areed145.github.io/seer/) | Reasoning over the other pieces, and memory of lessons |
| [Conn](https://areed145.github.io/conn/) | One screen over all of it |

The pieces connect through Relay, with events on NATS and requests over HTTP, never by importing each other's code.
Lattice ids are the only keys they share.

How they work together, with one alert followed end to end: [Ops OS architecture](https://areed145.github.io/relay/ops-os/).

Every other piece points at Lattice ids. Relay carries them in every envelope, Dispatch cases, Helm command targets
and Seer lessons name the entities they are about, Sigint reads its assets from Lattice, and Conn shows
them. Lattice reads none of the others. Its mint, merge, split and retirement events are served at `GET
/api/ns/<ns>/events`, and published on Relay as `lattice.<site>.entity.*` when `relay.url` is set.

## Quick start

```bash
pip install "git+https://github.com/areed145/lattice"
LATTICE_DATA_DIR=./data lattice serve &
python examples/demo.py http://localhost:8095      # a crm and a plant namespace
# open http://localhost:8095 for the console, or /web for the page
lattice -n crm                                     # the console in a terminal: settle suggested matches, browse, correct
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
Lattice and scores each step against the truth. See [the write-up](docs/project/use-cases.md).

## Docs

- **Tutorials:** [Getting started](docs/tutorials/index.md) · [User guides](docs/tutorials/guides/index.md): [Homelab](docs/tutorials/guides/homelab.md), [Asset register](docs/tutorials/guides/fuzer.md), [Customer 360](docs/tutorials/guides/customers.md)
- **How-to guides:** [Onboard a source](docs/how-to/onboard-a-source.md) · [Automated discovery](docs/how-to/automated-discovery.md) · [Review](docs/how-to/review.md) · [Write a client](docs/how-to/clients/index.md) · [Install](docs/how-to/install.md) · [Operate Lattice](docs/how-to/operate.md)
- **Reference:** [Configuration](docs/reference/configuration.md) · [Command line](docs/reference/cli.md) · [The console](docs/reference/console.md) · [Screens](docs/reference/screens.md) · [HTTP API and Python client](docs/reference/api.md)
- **Explanation:** [How it works](docs/explanation/index.md) · [Principle and scope](docs/explanation/scope.md) · [The ontology](docs/explanation/ontology.md) · [The three workflows](docs/explanation/workflows.md)
- **Project:** [Plan](docs/project/plan.md) · [Roadmap](docs/project/roadmap.md) · [Gaps](docs/project/gaps.md) · [Three use cases, tested](docs/project/use-cases.md)

The styled site is at [areed145.github.io/lattice](https://areed145.github.io/lattice/). Run `mkdocs serve` to preview it locally.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,docs]"
pytest -q
```

Lattice began as the entity service in [areed145/homelab](https://github.com/areed145/homelab). Since 0.2 it knows no
domain.
