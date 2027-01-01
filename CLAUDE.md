# Lattice

## Guiding principle

Lattice owns identity and relationships: what things exist, which records are the same thing, and how they connect.
It owns nothing about what those things do over time.

Every change must respect that boundary. Matching, ids, merges, the graph and their history are in scope. Readings,
metrics, state, alerts, workflows and source connectors are not: they belong to client projects that use Lattice's
ids and events. Lattice stays domain-free; meaning lives in each namespace's ontology. See
`docs/explanation/scope.md`.

## Ops OS

Lattice is one of the seven pieces of Ops OS: Lattice (identity), Relay (messages), Sigint (behavior), Dispatch
(work), Helm (control), Seer (reasoning and lessons) and Conn (one screen). The pieces connect through Relay,
with events on NATS and requests over HTTP, never by importing each other's code. Lattice ids are the only keys they
share.

The architecture, with the subjects each piece publishes and what is built or planned, is
https://areed145.github.io/relay/ops-os/ (source: `docs/ops-os.md` in the relay repo).
Keep it current when a link between pieces changes.

How every piece is built (repo layout, stack, APIs, messages, data, UI, security, observability, testing and
releases) is https://areed145.github.io/relay/conventions/ (source: `docs/conventions.md` in the relay repo). Follow
it in new code, fix a gap when you touch it, and change the page before changing a convention. Relay's
`tools/check_conventions.py` reports what each repo is missing.

Every domain word, with the piece that owns it, its class or schema name, its subjects and the words not to use, is
in the glossary at https://areed145.github.io/relay/ops-os/glossary/ (source: `docs/ops-os/glossary.md` in the
relay repo). Name classes, fields, subjects and screens from it, and add a row in the same pull request when you need
a new word.

Every other piece points at Lattice ids. Relay carries them in every envelope, Dispatch cases, Helm command targets
and Seer lessons name the entities they are about, Sigint reads its assets from Lattice, and Conn shows
them. Lattice reads none of the others. Its mint, merge, split and retirement events are served at `GET
/api/ns/<ns>/events`, and published on Relay as `lattice.<site>.entity.*` when `relay.url` is set.

Keep the "Part of Ops OS" section in `README.md` and `docs/index.md` the same in all seven repos, apart from which row
is this one.

## Conventions

- American English in code, docs and UI text.
- Docs are MkDocs Material (`mkdocs build --strict` must pass). Screenshots come from `tools/docs_screens.py` (UI) and `tools/docs_cli.py` (the user guides' terminal captures).
- Tests: `pytest -q`.

## Working here

This section is the same in all seven repos; `relay/tools/sync_devkit.py` writes it, so change it there. The rest is
in the [conventions](https://areed145.github.io/relay/conventions/).

- **Setup.** The dev container, or `make install`. Clone the seven repos side by side to work across them.
- **Commands.** `make check` (lint, types, tests, docs), `make fix`, `make demo`, `make conventions`. Skills:
  `/check`, `/ship`, `/release`, `/add-route`, `/add-subject`, `/new-plugin`. Hooks run ruff after each edit and
  block a commit that fails ruff, mypy or pytest.
- **Work from an issue.** Every change has a GitHub issue, and each pull request fixes one issue in one repo and
  says `Fixes areed145/relay#N`. Cross-piece work is in Relay's repo, by phase milestone; one piece's work is in its
  own repo. File what you find as an issue with a type and a priority rather than fixing it on the side, and keep no
  other list. Drill-found bugs come before new features. See *Work tracking* in the conventions.
- **Definition of done.** For a bug, a test or drill check that failed first; `make check` passes; a change to how
  pieces work together keeps every drill in `relay/drill/` passing; reference docs cover any changed route, MCP
  tool, command or config key; `CHANGELOG.md` has a line under Unreleased; `make conventions` shows nothing new; a
  changed link between pieces is in Relay's `docs/ops-os.md`; a settled design choice has a decision record. Never
  skip a test to get green, and never merge without a review from someone who didn't write the change.
