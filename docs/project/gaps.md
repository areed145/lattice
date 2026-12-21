# Gaps

What Lattice doesn't cover yet, and the questions still open. Gaps that span pieces are on the
[Ops OS gaps](https://areed145.github.io/relay/ops-os/gaps/) page.

## Not covered yet

- **Not on Relay.** Lattice's events are served at `GET /api/ns/<ns>/events`, but nothing publishes them, so the
  other pieces can't hear a merge ([relay#9](https://github.com/areed145/relay/issues/9)).
- **No MCP server.** Agents can't look entities up while they reason
  ([relay#26](https://github.com/areed145/relay/issues/26)).
- **Scale.** Resolve still re-clusters more than changed, fuzzy matching is capped at 3,000 values per block, and
  memory and export need work at a million records ([#14](https://github.com/areed145/lattice/issues/14),
  [#15](https://github.com/areed145/lattice/issues/15), [#16](https://github.com/areed145/lattice/issues/16)).
- **Changing the rules safely.** There's no server-side dry run of an ontology change, no test of match-rule changes
  against past decisions, and no ontology versioning ([#22](https://github.com/areed145/lattice/issues/22),
  [#23](https://github.com/areed145/lattice/issues/23), [#24](https://github.com/areed145/lattice/issues/24)).
- **Lineage.** Lattice doesn't record which source gave each value, and when
  ([#25](https://github.com/areed145/lattice/issues/25)).
- **Limits seen in the use cases.** Field priority applies to every kind alike, suggestions are computed 200 at a
  time, and a phone's private MAC brings the same question back after each change. See
  [Three use cases, tested](use-cases.md#limits-seen).

## Open questions

- Should field priority be set per kind, rather than one order for every kind?
