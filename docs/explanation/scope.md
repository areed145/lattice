# Principle and scope

!!! abstract "The guiding principle"
    **Lattice owns identity and relationships:** what things exist, which records are the same thing, and how they
    connect. **It owns nothing about what those things do over time.**

Every feature is measured against that sentence. If a change helps answer "what is this, is it the same as that, and
how are they connected?", it belongs in Lattice. If it records what a thing measured, did, cost or needs next, it
belongs in another system, which uses Lattice's ids to stay in step.

```mermaid
flowchart LR
  subgraph In[Feeds Lattice]
    CN[Connectors<br/>one per client]
    NER[Mention extraction<br/>NER]
  end
  subgraph Lattice[Lattice: identity and relationships]
    direction TB
    R[Records and identifiers] --> E[Entities<br/>stable ids] --> G[Relations<br/>the graph]
  end
  subgraph Out[Uses Lattice: behavior over time]
    TS[Time series,<br/>metrics, state]
    WF[Workflows,<br/>alerting]
  end
  CN -->|records, relations| Lattice
  NER -->|mentions to link| Lattice
  Lattice -->|ids, lookups| TS
  Lattice -->|merge, split,<br/>retire events| WF
```

## The test

Ask one question about any proposed feature:

**Is it about which thing this is, or how things connect? Or is it about what the thing does?**

- *Which thing, how connected*: inside. Matching, ids, merges, the graph, and the history of those.
- *What it does*: outside. Readings, status, events in the world, work to be done.

Time on its own isn't the line. Lattice keeps the history of identity (every mint, merge, split and retirement) and
dated relations (`installed_at` from April 2023), because those describe what a thing is and how it connected. What
it keeps no history of is behavior: a temperature, a balance, an outage or a work order.

## Inside Lattice

What it does today:

- **Resolution.** Records join on `exact` identifiers and decisions, and `unique` ones refuse bad merges.
- **Stable ids.** Ids survive renames, merges and splits, and every change is an event.
- **Relations.** Typed, optionally dated links between entities, which follow every merge.
- **Hierarchies.** Relation types that form a tree, with rules (one parent, which kinds may hold which) that are
  checked and listed as issues, and `tree` and `path` to walk them.
- **Golden values.** Each attribute comes from the best source, and conflicts are listed. Lattice picks between
  values but never interprets them.
- **Review.** Suggestions wait in a queue that filters and sorts by kind, source and confidence, issues wait with
  them, and decisions are kept. Who answers which pair, and by when, is outside: a work system follows the queue's
  changes.
- **Candidates for a mention.** Given words written elsewhere, the things they could mean. This is the half of NER that
  needs the register; finding the words in a text is outside.
- **Ontology.** Each namespace says what its words mean, so Lattice itself stays domain-free.

What would fit, by the same test (ideas, not yet built; probabilistic matching and standard exports to CSV, JSON
Lines, GraphML and Neo4j have shipped):

- Learned matching for the hard cases, behind the same suggest-and-review flow.
- More graph formats: JSON-LD or RDF.
- Ontology versioning and migration, and lineage (which source said what, and when).
- Webhooks or an event stream, so other systems react to merges, splits and retirements as they happen.

## Outside Lattice

| Belongs elsewhere | Where it goes | How it uses Lattice |
|---|---|---|
| Connectors that read a CRM, an ERP, a maintenance system or anything else | The client project that knows the source | Pushes records and relations |
| Extracting mentions from text (NER) | A pipeline or the client | Calls Lattice to link each mention to an entity |
| Time series, metrics and state | A time-series database or the client | Stores Lattice ids as the key |
| Workflows, maintenance and alerting | The systems that do the work | Follows Lattice's events to keep ids current |
| Assigning review to people, due dates, reminders, SLAs | A work system (tickets, tasks) | Follows the review queue's changes and opens and closes tasks to match |
| Dashboards and reports | The tools people already use | Reads the graph and lookups |

!!! tip "When a request doesn't fit"
    The usual answer is a client, not a feature. If a client needs Lattice to do something to support behavior
    elsewhere (a new lookup, an event it can follow), that part is identity or relationships, and it's in scope.
