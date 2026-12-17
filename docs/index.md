<div class="hero" markdown>

![Lattice logo](assets/logo/mark-dark.svg#only-dark){ .hero-logo }
![Lattice logo](assets/logo/mark-light.svg#only-light){ .hero-logo }

# Lattice

<p class="hero-tag">One answer to "which of these are the same thing, and how do they connect?"</p>

</div>

Every system that describes the world describes the same things many times over. A homelab has the router's Home
Assistant integration, its DHCP lease and its Proxmox node. A plant has the pump's SAP equipment record, its Maximo
asset and the tag on a P&ID. Every tool that wants one picture ends up writing its own rules to stitch these
together, and the rules drift apart.

Lattice is a service that keeps that answer in one place, for any domain. Clients push **records** (what one source
says about one thing) and **relations** (how things connect). Lattice resolves the records into **entities** with
stable ids, and serves the graph back over HTTP. It has no idea what a MAC address, a functional location or Home
Assistant is: each namespace's **ontology** says which identifiers match, which kinds exist and which source wins.

<div class="grid cards" markdown>

-   :material-vector-link: **Resolves**

    ---

    Records that share an identifier the ontology marks `exact` are one entity, when their kinds agree. A
    `unique` identifier (a serial number) refuses a merge that would give one entity two values.

    [How it works](how-it-works/index.md#resolution)

-   :material-identifier: **Keeps ids stable**

    ---

    Each entity keeps the id most of its records already had. A merged id points at the winner, ids are never
    reused, and every mint, merge, split and retirement is in the history.

    [Stable ids](how-it-works/index.md#stable-ids)

-   :material-graph-outline: **Hosts relations**

    ---

    Typed, optionally dated relations between records, entities or identifiers. They follow merges, so a link
    written against one source's record still lands on the resolved entity.

    [Relations](how-it-works/index.md#relations)

-   :material-scale-balance: **Picks golden values**

    ---

    Each attribute comes from the source the ontology ranks first, else the newest record. Values set on the
    entity win, and every disagreement between sources is listed.

    [Golden values](how-it-works/index.md#golden-values)

-   :material-lightbulb-on-outline: **Suggests**

    ---

    Identifiers marked `suggest` or `similar` raise pairs for a person (or a client's own scorer) to decide.
    "Same" and "different" decisions are kept on the records and survive every rebuild.

    [Review](how-it-works/index.md#suggestions-and-decisions)

-   :material-folder-multiple-outline: **Serves many clients**

    ---

    Each client gets its own namespace with its own ontology: Homelab's devices and Fuzer's asset register sit
    side by side and never mix.

    [Clients](clients/index.md)

</div>

## Records in, one graph out

```mermaid
flowchart LR
  subgraph Clients[Clients: connectors live with them]
    HL[Homelab connector<br/>Home Assistant, Proxmox,<br/>DHCP leases]
    FZ[Fuzer<br/>SAP, Maximo, JDE,<br/>PI, P&IDs]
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
    Home Assistant and Proxmox directly. Since 0.2 it knows no domain: the Home Assistant and Proxmox reading
    moves into a homelab connector. [Homelab on Lattice](clients/homelab.md) is the plan.
