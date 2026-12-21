# Fuzer on Lattice

[Fuzer](https://github.com/areed145/fuzer) fuses an oil and gas asset register from SAP, JDE, Maximo, PI, Energy
Components, P&IDs and operator logs. Its identity layer (records, a crosswalk to stable ids, canonical keys,
must-link and cannot-link pins, merge history, golden records by source priority, typed dated edges, an ontology
kept as data) is the same shape as Lattice's, which is why Lattice is built the way it is.

## The mapping

| Fuzer | Lattice |
|---|---|
| `source_record` (source, type, key) | A record: source `sap`, key `<type>/<key>`, kind from the mapping. |
| `entity_key` (tag key, well key, serial) | Identifiers: `tag_key` and `well_key` exact, `serial` exact and unique. Fuzer's tag grammar still computes the key. |
| Scored matches (0.60 to 0.90 to review, above to merge) | Fuzer's scorer posts `same` decisions above its threshold; the band in between goes to Lattice's suggestions (a `similar` description scheme) or stays in Fuzer's review queue. |
| `pinned_link` must-link and cannot-link | Decisions. A cannot-link covers the whole entity in both. |
| `crosswalk`, `fz-...` ids, `merged_into`, `id_event` | The crosswalk, `lt-...` ids, `merged_into` and the events. Fuzer can keep its own ids as an attribute. |
| Golden records with per-field priority | `fields` and `source_priority` in the ontology; a reviewer's choice is an override. |
| `edge` with dates, source and confidence | Relations with `valid_from`, `valid_to`, `source` and `confidence`. |
| `ontology_kind`, `ontology_relation` | The namespace's ontology, with `strict: true`. |

The starting ontology is
[`examples/plant/ontology.yaml`](https://github.com/areed145/lattice/blob/HEAD/examples/plant/ontology.yaml). A fuller
one, with an example register from seven sources run through every workflow, is in
[`examples/usecases/fuzer/`](https://github.com/areed145/lattice/tree/HEAD/examples/usecases/fuzer): see
[Three use cases, tested](../../project/use-cases.md#fuzer).

## What stays in Fuzer

Lattice is deliberately small. Fuzer keeps its source catalog and ingestion, its tag grammar, its scorer and review
thresholds, `review_on_conflict`, ISO 14224 classification, measurements, documents, incidents, Claude readers and
everything built on the register. Lattice resolves in memory on each write, which suits tens of thousands of
records per namespace; a Fuzer register at full size should batch its writes with `?resolve=false` and resolve once.

## A first step

The low-risk start is one way: after each register rebuild, Fuzer pushes its golden entities (one record per Fuzer
id, source `fuzer`) and its edges to Lattice. Other projects can then look up a Fuzer asset by tag, serial or id and
link to it, while Fuzer keeps resolving for itself. Moving resolution itself into Lattice is the second step.
