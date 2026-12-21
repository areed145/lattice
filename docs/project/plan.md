# Plan

## Goal

Lattice owns identity and relationships: what things exist, which records are the same thing, and how they connect.
Several systems describe the same things; Lattice gives each one stable id, keeps the graph between them, and keeps
the history of every merge, split and decision. It owns nothing about what those things do over time.

**Done when**, in Ops OS, a Lattice merge shows in Relay's console with the right entity ids
([phase 2](https://github.com/areed145/relay/milestone/2) of the Ops OS roadmap), so every other piece hears about
identity changes. On its own, Lattice aims to be fast and correct at a million records (its own phase 1).

## Decisions already made

- **Guiding principle:** identity and relationships only. Matching, ids, merges, the graph and their history are in
  scope; readings, metrics, state, alerts, workflows and source connectors are not. See
  [Principle and scope](../explanation/scope.md).
- **Clients push; Lattice reads no sources.** Connectors live in the client projects that use Lattice's ids.
- **Domain-free.** Meaning lives in each namespace's ontology, never in code.
- **Decisions survive every sync.** A person's answer to a suggestion, and every override, is kept and reapplied.
- **One process and one SQLite file** by default, with a pull event feed at `GET /api/ns/<ns>/events`.
- **Lattice reads none of the other pieces.** They read it.
