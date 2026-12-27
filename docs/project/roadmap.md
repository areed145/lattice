# Roadmap

Lattice has two roadmaps. Its own capabilities are tracked in four milestones in its repo, under
[the roadmap issue](https://github.com/areed145/lattice/issues/32). Its share of Ops OS is tracked in Relay's
milestones, with the issues labeled `lattice`; the [Ops OS roadmap](https://areed145.github.io/relay/ops-os/roadmap/)
has the order of every phase.

## Where things stand

Version 0.2, used on real data in three tested use cases. Shipped beyond the core: probabilistic match scoring,
import and export (CSV, JSON Lines, GraphML, Neo4j), the pull event feed with `lattice events --follow`, per-source
value mapping, batch decisions and `lattice accept` rules, a prioritized review queue, containment trees with
validation rules, the terminal console with maps of a hierarchy and of one thing's connections, and events on Relay. Lattice is
on at the lake house, where it knows both houses' devices.

## Lattice's phases

| Phase | Aim | Open |
|---|---|---|
| [1. Scale foundation](https://github.com/areed145/lattice/milestone/1) | Identity writes and graph reads fast and correct at 1M records | [#14](https://github.com/areed145/lattice/issues/14) incremental resolve, [#15](https://github.com/areed145/lattice/issues/15) blocked fuzzy matching without the 3,000-value cap, [#16](https://github.com/areed145/lattice/issues/16) memory, streamed export and CLI timeouts |
| [2. Identity work at scale](https://github.com/areed145/lattice/milestone/2) | Review, link mentions and follow changes at volume | [#18](https://github.com/areed145/lattice/issues/18) entity linking API, [#19](https://github.com/areed145/lattice/issues/19) webhooks for identity events |
| [3. Hierarchy and governance](https://github.com/areed145/lattice/milestone/3) | Safe ontology and match-rule changes, and where every value came from | [#22](https://github.com/areed145/lattice/issues/22) server-side ontology dry run, [#23](https://github.com/areed145/lattice/issues/23) test match-rule changes against past decisions, [#24](https://github.com/areed145/lattice/issues/24) ontology versioning, [#25](https://github.com/areed145/lattice/issues/25) lineage, [#26](https://github.com/areed145/lattice/issues/26) reconciliation API |
| [4. Terminal views and extras](https://github.com/areed145/lattice/milestone/4) | Rich terminal views, code lists and graph formats | [#29](https://github.com/areed145/lattice/issues/29) code lists as data, [#30](https://github.com/areed145/lattice/issues/30) JSON-LD and RDF export |

Phase 1 is the critical path: #14 unblocks most of phases 2 and 3.

## Lattice in Ops OS

Built: mints, merges, splits and retirements on Relay ([relay#9](https://github.com/areed145/relay/issues/9)), Sigint's assets from Lattice ([relay#78](https://github.com/areed145/relay/issues/78)), 
what a failure reaches ([relay#72](https://github.com/areed145/relay/issues/72)), interfaces in ontologies ([relay#76](https://github.com/areed145/relay/issues/76)), and positions with the equipment
installed at them over time ([relay#77](https://github.com/areed145/relay/issues/77)).

Next:

1. **Take over from the home's entity service** ([relay#213](https://github.com/areed145/relay/issues/213)), so there is one place where the home's things are kept.
2. **An MCP server** ([relay#26](https://github.com/areed145/relay/issues/26)), so Seer and other agents can look entities up while they reason.
