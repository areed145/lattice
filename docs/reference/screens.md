# Screens

Lattice's page, served at `/web`, has a tab for each job. ([The console](console.md) is what `/` opens.) The page and the [HTTP API](api.md)
show the same data: anything you can do in the page, a client can do through the API.

The screenshots use a small, made-up asset register. It has four sources, each knowing part of the picture: an ERP,
a maintenance system (`cmms`), an inventory scanner and purchasing. They're regenerated from the running code by
`tools/docs_screens.py` (see [Regenerating these](#regenerating-these)).

| Tab | What it's for | Used in |
|---|---|---|
| [Entities](#entities) | Find an entity and see every source's records behind it | [Discovery](../how-to/automated-discovery.md) |
| [Entity page](#entity-page) | One entity: golden values, conflicts, relations, records; rename or split | [Review](../how-to/review.md) |
| [Graph](#graph) | The whole namespace as a network | |
| [Suggestions](#suggestions) | Pairs that may be one thing, for a "same" or "different" | [Review](../how-to/review.md) |
| [Issues](#issues) | Joins Lattice refused, and relations that point at nothing | [Review](../how-to/review.md) |
| [Ontology](#ontology) | What the namespace declares next to what its sources actually send | [Onboarding](../how-to/onboard-a-source.md) |
| [History](#history) | Every new, merged, split and retired id | [Discovery](../how-to/automated-discovery.md) |

The header carries the namespace picker. The pills under the title count entities, records, relations, records per
source and open issues, so a source that stopped syncing shows up at a glance.

## Entities

![The Entities tab: a searchable table of entities with their kind, sources, record count and id](../assets/screens/entities-light.png#only-light)
![The Entities tab: a searchable table of entities with their kind, sources, record count and id](../assets/screens/entities-dark.png#only-dark)

Search covers names, keys, identifiers and attributes. The chips filter by kind. **Sources** shows which systems
know each entity: "Chilled water pump 1" is in both the ERP and the maintenance system, joined by its asset tag.

!!! tip "The amber dot"
    A dot after a name means its sources disagree on at least one value. Open the entity to see each source's
    value and which one won.

## Entity page

![An entity page: attributes with each source's value, relations with a small graph, and the records behind it](../assets/screens/entity-light.png#only-light)
![An entity page: attributes with each source's value, relations with a small graph, and the records behind it](../assets/screens/entity-dark.png#only-dark)

- **Attributes** are the golden values. Where sources disagree, the line under the value lists each source's
  value. Here the ontology ranks `cmms` first for `manufacturer`, so "ACME PUMPS INC" wins over the ERP's "Acme".
- **Set name** overrides the name for this entity only. It wins over every source and survives merges. Clear it to
  go back to the sources' name.
- **Relations** lists each link, its direction and the source that wrote it, with a graph of the neighbors.
- **Records** are the source records behind the entity. Open one to see its reference, identifiers and attributes,
  and **Not this thing: split it off** if it doesn't belong.

## Graph

![The Graph tab: entities as colored nodes by kind, joined by their relations](../assets/screens/graph-light.png#only-light)
![The Graph tab: entities as colored nodes by kind, joined by their relations](../assets/screens/graph-dark.png#only-dark)

Every entity and relation in the namespace. Node colors come from the ontology's `kinds`. **Find in the graph**
highlights a node, and clicking a node opens its entity page.

## Suggestions

![The Suggestions tab: pairs with a score, the reason, and Same thing and Different buttons](../assets/screens/suggestions-light.png#only-light)
![The Suggestions tab: pairs with a score, the reason, and Same thing and Different buttons](../assets/screens/suggestions-dark.png#only-dark)

Pairs that share a `suggest` identifier, or have `similar` ones within the threshold. Each card gives the score and
the evidence. **Same thing** joins the pair; **Different** keeps it apart for good.

After a decision, the pair leaves the list and the decision is listed below it, with **Undo**:

![The Suggestions tab after a decision: one pair left, and a Decisions card with Undo](../assets/screens/decided-light.png#only-light)
![The Suggestions tab after a decision: one pair left, and a Decisions card with Undo](../assets/screens/decided-dark.png#only-dark)

## Issues

![The Issues tab: a refused join with its reason, and a relation end that names no entity](../assets/screens/issues-light.png#only-light)
![The Issues tab: a refused join with its reason, and a relation end that names no entity](../assets/screens/issues-dark.png#only-dark)

- **Not joined**: two records share an `exact` identifier, but joining them would give one entity two values of a
  `unique` one. Here a spare motor was booked under the pump's asset tag with its own serial number.
- **Relation end not found**: a relation points at a reference no entity has, or more than one has. Here purchasing
  has an order for a serial number no other source knows yet.

## Ontology

![The Ontology tab: kinds, relation types and identifier schemes, with counts and whether each is declared](../assets/screens/ontology-light.png#only-light)
![The Ontology tab: kinds, relation types and identifier schemes, with counts and whether each is declared](../assets/screens/ontology-dark.png#only-dark)

The namespace's [ontology](../explanation/ontology.md) next to what its sources actually send. Anything in use
but not declared is marked **not declared**, which is the first thing to check when you onboard a source.

## History

![The History tab: a merge at the top, then the new entities from the first sync](../assets/screens/history-light.png#only-light)
![The History tab: a merge at the top, then the new entities from the first sync](../assets/screens/history-dark.png#only-dark)

Every id event, newest first: **new entity**, **merged into** (the id now points at the winner), **split** and
**retired**. Clients that store Lattice ids follow the same list from `GET /api/ns/<ns>/events?since=<seq>`.

## Regenerating these

```bash
pip install -e . playwright && playwright install chromium
python tools/docs_screens.py
```

The script starts a throwaway Lattice on a free port, loads the asset register, answers one suggestion, runs a second
inventory scan, and captures each screen in light and dark. It also writes the
[command-line banner](cli.md). Run it after any change to the page, and commit the images with
the change.
