<div class="hero" markdown>

<p class="hero-eyebrow"><a href="#ops-os">Part of Ops OS</a></p>

![Lattice logo](assets/logo/mark-dark.svg#only-dark){ .hero-logo }
![Lattice logo](assets/logo/mark-light.svg#only-light){ .hero-logo }

# Lattice

<p class="hero-tag">One answer to "which of these are the same thing, and how do they connect?"</p>

</div>

<div class="principle" markdown>

**Lattice owns identity and relationships:** what things exist, which records are the same thing, and how they
connect. **It owns nothing about what those things do over time.**

[The guiding principle and what's in scope](explanation/scope.md)

</div>

Every system that describes the world describes the same things many times over. A customer is a contact in the
CRM, an account in billing and a requester in the support desk. A pump is an equipment record in the ERP, an asset
in the maintenance system and a line in the inventory scan. Every tool that wants one
picture ends up writing its own rules to stitch these together, and the rules drift apart.

Lattice is a service that keeps that answer in one place, for any domain. Clients push **records** (what one source
says about one thing) and **relations** (how things connect). Lattice resolves the records into **entities** with
stable ids, and serves the graph back over HTTP. It has no idea what a serial number, a tax id or a functional
location is: each namespace's **ontology** says which identifiers match, which kinds exist and which source wins.

<div class="grid cards" markdown>

-   :material-vector-link: **Resolves**

    ---

    Records that share an identifier the ontology marks `exact` are one entity, when their kinds agree. A
    `unique` identifier (a serial number) refuses a merge that would give one entity two values.

    [How it works](explanation/index.md#resolution)

-   :material-identifier: **Keeps ids stable**

    ---

    Each entity keeps the id most of its records already had. A merged id points at the winner, ids are never
    reused, and every mint, merge, split and retirement is in the history.

    [Stable ids](explanation/index.md#stable-ids)

-   :material-graph-outline: **Hosts relations**

    ---

    Typed, optionally dated relations between records, entities or identifiers. They follow merges, so a link
    written against one source's record still lands on the resolved entity.

    [Relations](explanation/index.md#relations)

-   :material-scale-balance: **Picks golden values**

    ---

    Each attribute comes from the source the ontology ranks first, else the newest record. Values set on the
    entity win, and every disagreement between sources is listed.

    [Golden values](explanation/index.md#golden-values)

-   :material-lightbulb-on-outline: **Suggests**

    ---

    Identifiers marked `suggest` or `similar` raise pairs for a person (or a client's own scorer) to decide.
    "Same" and "different" decisions are kept on the records and survive every rebuild.

    [Review](explanation/index.md#suggestions-and-decisions)

-   :material-folder-multiple-outline: **Serves many clients**

    ---

    Each client gets its own namespace with its own ontology: a customer base and an asset register sit side by
    side and never mix.

    [Clients](how-to/clients/index.md)

</div>

## The page

![The Entities tab: a searchable table of entities with their kind, sources, record count and id](assets/screens/entities-light.png#only-light)
![The Entities tab: a searchable table of entities with their kind, sources, record count and id](assets/screens/entities-dark.png#only-dark)

One page, with a tab for each job: entities, the graph, suggestions, issues and the ontology. See
[The page](reference/screens.md).

## Records in, one graph out

```mermaid
flowchart LR
  subgraph Clients[Clients: connectors live with them]
    CR[CRM connector<br/>CRM, billing,<br/>support desk]
    AS[Asset connector<br/>ERP, maintenance,<br/>inventory]
    SC[A script]
  end
  O[Ontology<br/>per namespace] --> R
  Clients -->|records, relations| API[HTTP API]
  API --> DB[(SQLite)]
  DB --> R[Resolve<br/>entities, stable ids,<br/>golden values]
  R --> DB
  P[People<br/>Lattice UI] -->|decisions,<br/>overrides| API
  DB --> Q[Lookups, entities,<br/>neighbors, graph]
  Q --> Clients
```

1. **Push.** A client sends its records and relations, usually a full sync per source (`replace: true`).
2. **Resolve.** Lattice joins records on their identifiers and decisions, keeps ids stable and picks golden values.
3. **Review.** Suggestions and conflicts wait in the UI (or the API) for a decision.
4. **Read.** Clients look up an entity by any record, id or identifier, and walk the graph.

!!! note "Where it came from"
    Lattice began as the entity service in [areed145/homelab](https://github.com/areed145/homelab), where it read
    one set of sources directly. Since 0.2 it knows no domain: what to read and what it means lives in each
    client's connector and ontology. See [Clients](how-to/clients/index.md).

## Part of Ops OS { #ops-os }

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
