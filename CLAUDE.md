# Lattice

## Guiding principle

Lattice owns identity and relationships: what things exist, which records are the same thing, and how they connect.
It owns nothing about what those things do over time.

Every change must respect that boundary. Matching, ids, merges, the graph and their history are in scope. Readings,
metrics, state, alerts, workflows and source connectors are not: they belong to client projects that use Lattice's
ids and events. Lattice stays domain-free; meaning lives in each namespace's ontology. See
`docs/how-it-works/scope.md`.

## Ops OS

Lattice is one of the seven pieces of Ops OS: Lattice (identity), Relay (messages), Sigint (behavior), Dispatch
(work), Helm (control), Seer (reasoning and lessons) and Conn (one screen). The pieces talk over HTTP, MCP and Relay,
never by importing each other's code. Lattice ids are the only keys they share.

The architecture, with the subjects each piece publishes and what is built or planned, is
https://areed145.github.io/relay/ops-os/ (source: `docs/ops-os.md` in the relay repo).
Keep it current when a link between pieces changes.

How every piece is built (repo layout, stack, APIs, messages, data, UI, security, observability, testing and
releases) is https://areed145.github.io/relay/conventions/ (source: `docs/conventions.md` in the relay repo). Follow
it in new code, fix a gap when you touch it, and change the page before changing a convention. Relay's
`tools/check_conventions.py` reports what each repo is missing.

Every other piece points at Lattice ids. Relay carries them in every envelope, Dispatch cases, Helm command targets
and Seer lessons name the entities they are about, Sigint is to read its asset hierarchy from Lattice, and Conn shows
them. Lattice reads none of the others. Its mint, merge, split and retirement events are served at `GET
/api/ns/<ns>/events`; publishing them on Relay is planned, not built yet.

Keep the "Part of Ops OS" section in `README.md` and `docs/index.md` the same in all seven repos, apart from which row
is this one.

## Conventions

- American English in code, docs and UI text.
- Docs are MkDocs Material (`mkdocs build --strict` must pass). Screenshots come from `tools/docs_screens.py` (UI) and `tools/docs_cli.py` (the user guides' terminal captures).
- Tests: `pytest -q`.
