# How it works

Lattice keeps a graph per **namespace**. Clients write **records** and **relations** into it; Lattice resolves the
records into **entities**. Nothing in Lattice knows a domain: what the words mean is up to the namespace's
[ontology](ontology.md) and its clients.

```mermaid
flowchart LR
  R[Records<br/>source, key, kind, name,<br/>identifiers, attributes] --> M[Match<br/>decisions, then<br/>exact identifiers]
  D[Decisions<br/>same / different] --> M
  M --> I[Stable ids<br/>keep, merge, split,<br/>mint, retire]
  I --> G[Golden values<br/>overrides, priority,<br/>newest]
  O[Ontology] --> M & G
  G --> E[(Entities)]
  L[Relations<br/>from, to, type, dates] --> E
  M --> S[Suggestions<br/>and issues]
```

## Namespaces

A namespace is one graph with one ontology: `crm`, `plant`, `demo`. Names are lowercase letters, digits, `_` or
`-`. The first write to a namespace creates it with an empty ontology. Namespaces never share records, entities or
decisions, so two clients with different ideas of what an "account" is can use one Lattice.

## Records

A record is what one source says about one thing. Its identity is its **source** (the system it came from: `crm`,
`sap`, `billing`) and its **key** there.

```json
{"source": "sap", "key": "10004711", "kind": "equipment", "name": "Export pump",
 "identifiers": {"serial": "SN40123", "tag_key": ["20-P-1001A"]},
 "attributes": {"manufacturer": "Sulzer", "model": "MSD-D 4x6x11"},
 "observed_at": "2026-12-17T08:00:00Z"}
```

| Field | What it is |
|---|---|
| `source`, `key` | The record's identity. Written again, it replaces the earlier version. |
| `kind` | What the thing is, in the namespace's own words. Optional. |
| `name` | What this source calls it. |
| `identifiers` | `{scheme: value or [values]}` (or `[[scheme, value], ...]`): what can match it to other records. |
| `attributes` | Anything else, as JSON. Lattice only picks between sources' values; it never reads them. |
| `observed_at` | When the source said so (default: when Lattice got it). Newer wins where no source is ranked. |
| `previous_keys` | Keys this record had before. The record keeps its entity, and the old refs still resolve. |

A batch with `replace: true` is the source's full set: its records that aren't in the batch are removed. That is how
a connector syncs: send everything each time, and Lattice works out what changed. A record that is the same as
before isn't rewritten.

## Resolution

After each write that can change who is who, Lattice resolves again the part of the namespace that write could
have moved: the records it touched, and every record joined to those through a shared `exact` identifier, an
entity they belonged to, or a "same" decision. Nothing outside that set can join, split or change, so a one-record
write costs milliseconds however big the namespace is. The result is the same as resolving everything; a test runs
random writes both ways and compares them. The whole namespace is resolved after an ontology change, with
probabilistic scoring (its model is fitted on every pair), and on `POST /api/ns/<ns>/resolve`.

The rules:

1. **"Same" decisions** join their records, whatever else says.
2. **Exact identifiers.** Records with the same normalized value of a scheme marked `exact` (the default) join,
   when their kinds agree or one has no kind (or the scheme says `across_kinds`). Kinds are compared across each
   whole entity, so a record with no kind can't join a pump to a motor: the second join is refused and listed as
   an issue ("kinds differ: pump and motor").
3. **Refusals.** A join is refused when a "different" decision holds between the two sides, or when it would give
   one entity two values of a `unique` scheme (sides whose values don't overlap). Each refusal is listed on the
   Issues tab with the reason, except one a "different" decision explains: that's the decision working.

A "different" decision covers the whole entity: once A and B are decided different, nothing that joins A can join
anything that joins B. That is what stops a review queue asking the same question again about another source's copy.

Identifiers marked `suggest`, `similar` or `lookup` never join anything (see [the ontology](ontology.md#identifiers)).

## Stable ids

Each entity has an opaque id, `lt-` and ten characters. It says nothing about kind or name, so it survives both
changing. On every resolve:

- A cluster of records keeps the id most of them already had. On a tie, it keeps the id of the record that
  arrived first.
- When two entities merge, the smaller one's id points at the winner (`merged_into`). Asking for it returns the
  winner, with `requested` saying which id was asked for. Overrides set on the merged id carry over at once.
- When an entity splits, the bigger side keeps the id and the rest get new ones.
- An entity whose records are all gone is **retired**. When one of its records comes back, under the same source and
  key, so does the entity: with its id, and with the values set by hand. The event is a mint with `returned: true`.
  When the record now belongs to another thing, the old id merges into that one, as in any merge.
- An id is never given to another thing.

Every mint, merge, split and retirement is an event: `GET /api/ns/<ns>/events?since=<seq>` lets a client follow
them, and the History tab lists them.

## Golden values

An entity's `name`, `kind` and each attribute come from its records:

1. A value **set by hand** on the entity (an override) wins.
2. Else the first source in the field's `priority` (from the ontology's `fields`, else its `source_priority`).
3. Else the newest `observed_at`, then the earliest record.

When sources disagree on a field, the entity lists every source's value under `conflicts`. Overrides are kept on the
entity id, and carry over when it merges.

## Relations

A relation is a typed link from one thing to another, written by a source:

```json
{"type": "installed_at", "from": "serial=SN40123", "to": "sap:OSB-20-P1001A",
 "valid_from": "2023-04-01", "valid_to": null, "confidence": 0.95, "attributes": {"by": "work order 4711"}}
```

Either end is a **reference**:

| Reference | Means |
|---|---|
| `lt-3f9a0c2b1d` | An entity id (a merged id follows to the winner). |
| `<source>:<key>` | A record, so the relation lands wherever that record resolves. |
| `<scheme>=<value>` | The one entity with that identifier (normalized as the ontology says). |

Relations are kept as written. Each end is also stored as the entity it resolves to, refreshed on every resolve and
indexed, so they follow every merge and split and an entity's relations are one indexed read, even on a million
records. An end that names no entity (or more than one) is listed as an issue. When some relation types form a
tree (a part in a system, a subsidiary under its parent), the ontology can declare it a
[hierarchy](ontology.md#hierarchies) with rules, and the console's Tree tab and the API's `tree` and `path` walk it. `valid_from` and `valid_to` make a relation dated; `?at=`
on a read keeps only those valid then. A relation's identity is its source and `key` (default: type, from and to),
and a batch with `replace: true` is that source's full set, as for records.

## Edits by hand

What a person changes is kept beside what the sources say, never written over it:

| A person | Lattice keeps | When the source is loaded again |
|---|---|---|
| Sets a value | The value on the entity | The value set by hand still wins; the entity page shows both. |
| Adds a thing or a relation | A record or relation of the source `hand` | No source's load touches it. |
| Corrects a relation, or takes it away | The correction, and what the source says | The correction holds, over whatever the source says now. |
| Retires a thing | Its records, set aside | They stay aside, so it doesn't come back. |

Changes made together are one **edit**, with who made it and why, and one undo. An undo gives back what the sources say
now, not what they said on the day of the edit. The name `hand` is Lattice's: a full load can't use it. How to do each is in
[Keep it up to date](../how-to/maintain.md), and why it works this way is in the
[decision](decisions/0002-edits-sit-over-what-sources-say.md).

## Suggestions and decisions

Pairs that may be one thing are **suggestions**: they share a value of a `suggest` scheme, or have values of a
`similar` scheme within its threshold. Each has a score: by rules, or, with
[probabilistic scoring](ontology.md#scoring), a match probability that weighs all the evidence between the two.
Pairs decided different, and pairs a `unique` scheme keeps apart, aren't suggested. The open ones form the
[review queue](../how-to/review.md#the-review-queue), filtered and sorted by kind, source and confidence, with a
change feed of pairs opening and closing. People answer them in the UI or the terminal; a client with its own scorer
(Fuzer's, say) can post decisions directly:

```json
{"a": "jde:880211", "b": "maximo:OSB/20/P-1001A", "same": true, "by": "fuzer", "why": "score 0.93"}
```

A decision is stored against records, not entity ids, so it holds through every rebuild. Deleting it undoes it.

Splitting one record off a thing is a "different" decision between it and each of the others, which stay together and
are taken back together ([decision 1](decisions/0001-a-split-is-one-decision.md)).
