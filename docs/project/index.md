# Project

Lattice is developed in the open at [areed145/lattice](https://github.com/areed145/lattice). It is the identity piece
of Ops OS, and every other piece points at its ids.

- [Plan](plan.md): what Lattice is for, what done looks like, and the decisions already made.
- [Roadmap](roadmap.md): where things stand and what comes next, in Lattice's own phases and Relay's Ops OS
  milestones.
- [Gaps](gaps.md): what Lattice doesn't cover yet, and the open questions.
- [Three use cases, tested](use-cases.md): a homelab, an oil and gas asset register and a customer master run through
  the same three workflows in one Lattice, as a check that the engine stays domain-free.

For Ops OS as a whole, see the [plan](https://areed145.github.io/relay/ops-os/plan/),
[roadmap](https://areed145.github.io/relay/ops-os/roadmap/) and [gaps](https://areed145.github.io/relay/ops-os/gaps/)
in Relay's docs.

## Changelog

The current version is 0.2. Each change lands as a pull request, so the
[merged pull requests](https://github.com/areed145/lattice/pulls?q=is%3Apr+is%3Amerged) are the change history.

- **0.2:** clients push records and relations; Lattice reads no sources itself and knows no domain. The ontology
  moved into each namespace.
- **0.1:** the entity service in [areed145/homelab](https://github.com/areed145/homelab), which read Home Assistant
  and Proxmox directly and kept its rules in `model.yaml`.

## Contributing

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,docs]"
pytest -q                     # engine, store, API and client tests
mkdocs build --strict         # these docs; must pass
```

- Use American English in code, docs and UI text.
- Screenshots come from `tools/docs_screens.py` (the page) and `tools/docs_cli.py` (the guides' terminal captures) and `tools/docs_maintain.py` (the console in [Keep it up to date](../how-to/maintain.md)).
  Regenerate them rather than editing images by hand.
- Keep the docs in the shared [Diátaxis](https://diataxis.fr/) order: Home, Tutorials, How-to guides, Reference,
  Explanation, Project. A page teaches (tutorial), gets a job done (how-to), states facts to look up (reference) or
  explains why (explanation); the Project pages hold the plan, roadmap and gaps.
