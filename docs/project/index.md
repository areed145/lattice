# Project

Lattice is developed in the open at [areed145/lattice](https://github.com/areed145/lattice). This page covers where
it's going, what changed, and how to work on it.

## Scope

Every change has to respect the [guiding principle](../how-it-works/scope.md): Lattice owns identity and
relationships, and nothing about what things do over time. Matching, ids, merges, the graph and their history are
in scope. Readings, metrics, state, alerts, workflows and source connectors belong to the client projects that use
Lattice's ids.

## Roadmap

Planned work is tracked in [GitHub issues](https://github.com/areed145/lattice/issues).

## Changelog

The current version is 0.2. Each change lands as a pull request, so the
[merged pull requests](https://github.com/areed145/lattice/pulls?q=is%3Apr+is%3Amerged) are the change history.

- **0.2:** clients push records and relations; Lattice reads no sources itself and knows no domain. The ontology
  moved into each namespace.
- **0.1:** the entity service in [areed145/homelab](https://github.com/areed145/homelab), which read Home Assistant
  and Proxmox directly and kept its rules in `model.yaml`.

## Use cases, tested

[Three use cases, tested](../workflows/use-cases.md) runs a homelab, an oil and gas asset register and a customer
master through the same three workflows in one Lattice, as a check that the engine stays domain-free.

## Contributing

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,docs]"
pytest -q                     # engine, store, API and client tests
mkdocs build --strict         # these docs; must pass
```

- Use American English in code, docs and UI text.
- Screenshots come from `tools/docs_screens.py` (the page) and `tools/docs_cli.py` (the guides' terminal captures).
  Regenerate them rather than editing images by hand.
- Keep the docs in the shared order: Home, Getting started, Concepts, Guides, Reference, Operations, Project.
