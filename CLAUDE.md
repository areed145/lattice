# Lattice

## Guiding principle

Lattice owns identity and relationships: what things exist, which records are the same thing, and how they connect.
It owns nothing about what those things do over time.

Every change must respect that boundary. Matching, ids, merges, the graph and their history are in scope. Readings,
metrics, state, alerts, workflows and source connectors are not: they belong to client projects that use Lattice's
ids and events. Lattice stays domain-free; meaning lives in each namespace's ontology. See
`docs/how-it-works/scope.md`.

## Conventions

- American English in code, docs and UI text.
- Docs are MkDocs Material (`mkdocs build --strict` must pass). Screenshots come from `tools/docs_screens.py` (UI) and `tools/docs_cli.py` (the user guides' terminal captures).
- Tests: `pytest -q`.
