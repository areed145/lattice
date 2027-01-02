# HTTP API

Everything is JSON. A namespace's routes are under `/api/ns/<ns>`. Writes need `Authorization: Bearer <token>` when
a token is configured (a client's token only for its own namespaces, or a person's [own sign-in](configuration.md#people-who-sign-in)), and a body that is JSON (or YAML, where noted). An error is `{"error": "..."}` with 400 (bad
input), 401 (no or wrong token), 403 (a token for other namespaces, or read-only, or `by` naming someone else than who signed in), 404 (no such namespace, record or entity) or 415 (a body that isn't JSON or YAML).

## References

Wherever a route takes a thing, it takes a reference: an entity id (`lt-3f9a0c2b1d`; a merged id follows to the
winner), a record (`<source>:<key>`, such as `sap:10004711` or `crm:0031x/a`), or an identifier (`<scheme>=<value>`,
such as `serial=SN40123`, normalized as the ontology says). In JSON, `{"entity": ...}`, `{"source": ..., "key": ...}`
and `{"scheme": ..., "value": ...}` work too.

## Service

| Method and path | Returns |
|---|---|
| `GET /` | [The console](console.md#in-the-browser), in the browser. With `console.on: false`, it redirects to `/web`. |
| `GET /web` | [The page](screens.md). |
| `GET /terminal/session` | Whether this browser may open the console: 200 or 401. |
| `POST /terminal/session` | Signs a browser in to the console with `{"token": ...}`, the admin token, and sets a cookie that opens only the console. |
| `WS /terminal/ws` | The console's screen, for the page at `/`. |
| `GET /healthz` | `ok`. |
| `GET /api/` | `{name, version, config, namespaces: [{name, label, description, entities}], you}`: only the namespaces the caller can read, and `you` (the token's client name, `admin`, or the person, with `signed_in`) when tokens are on. |
| `GET /api/cards?entity=<id>` | `{cards: [...]}`: where the thing is, what is in it, what it is connected to, and its details with the source of each, in [the shape every piece uses](https://areed145.github.io/relay/reference/cards/). It looks in every namespace the caller can read, and has none for a thing that is in no such one. |

## Namespace and ontology

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/ns/<ns>` | | `{name, ontology, sources, entities, records, relations, suggestions, issues}`: counts and the sources that have written. |
| `PUT /api/ns/<ns>` | `{ontology}` | Creates the namespace (and sets its ontology). |
| `GET /api/ns/<ns>/ontology` | | The ontology. `?format=yaml` for YAML. |
| `PUT /api/ns/<ns>/ontology` | the ontology, JSON or YAML | Sets it and resolves again. 400 lists every problem. |
| `GET /api/ns/<ns>/ontology/report` | | Kinds, relation types and schemes in use, which are declared, and relations whose ends break their type's `from`/`to`. |
| `GET /api/ns/<ns>/interfaces` | | `{interfaces: [{name, label, description, signals, verbs, kinds, entities, missing_total, missing}]}`: each [interface](../explanation/ontology.md#interfaces) declared. `kinds` maps each kind that implements it to its `where` and `signals`, `entities` counts the things that have it, and `missing` lists those with nothing to give a signal, as `{signal, entity, kind, name}`. `?limit=` (500) is for `missing`. |

## Records

| Method and path | Body | Returns |
|---|---|---|
| `POST /api/ns/<ns>/records` | `{source, replace, records: [...]}` | `{added, updated, unchanged, removed, resolve}`. `?resolve=false` skips resolving (then `POST .../resolve` once at the end). |
| `GET /api/ns/<ns>/records` | | `{total, records}`. `?source=`, `?limit=` (500), `?offset=`. |
| `GET /api/ns/<ns>/records/<source>/<key>` | | One record, with the entity it resolved to. An old key from `previous_keys` works. |
| `DELETE /api/ns/<ns>/records/<source>/<key>` | | Removes it and resolves again. |
| `GET /api/ns/<ns>/sources` | | `[{source, records, relations, last_sync, last_update, last_counts}]`. `last_sync` is when the source last sent records or relations, even if nothing changed; `last_update` when one of its records last changed; `last_counts` what its last sync of each changed. |
| `POST /api/ns/<ns>/sync` | `{sources: [{source, records, relations}], dry_run, force, min_ratio}` | Several sources' full sets at once, then one resolve. A key that's there replaces that part of the source; a missing one leaves it alone. Returns `{sources: {source: {records, relations}}, resolve}`, each with added, updated, unchanged and removed. A source whose records would fall below `min_ratio` (default 0.5) of what it has is refused unless `force`. With `dry_run: true` nothing changes, and the answer says what would: `{sources, entities: {now, after}, events, changes, refused, shrinks}`, where `changes` lists each id that would be minted (as `new-1`, `new-2`...), merged, split or retired. |
| `POST /api/ns/<ns>/resolve` | `{cause}` (optional) | Resolves the whole namespace again: `{entities, changed, events, issues}`. The cause is kept with the events. Writes resolve only what they could move, and their `resolve` result says how much in `scope: {records, entities}`. |

A record is `{source, key, kind, name, identifiers, attributes, observed_at, previous_keys}`; see
[records](../explanation/index.md#records). With `replace: true`, the batch is the source's full set.

## Entities and lookups

| Method and path | Returns |
|---|---|
| `GET /api/ns/<ns>/lookup?ref=<ref>` | `{ref, entities: [ids]}`. `?scheme=&value=` works too. An identifier several entities share returns them all. |
| `POST /api/ns/<ns>/lookup` `{refs: [...]}` | `{entities: {ref: id, null, or [ids]}}`, for many at once. |
| `GET /api/ns/<ns>/match?text=<words>` | What words written somewhere else, such as on a drawing, could mean: `{text, things: [{id, kind, class, name, description, score, why}]}`, best first, from 1 (it is called so) to 0.5. `W 1O1` finds `W-101`, and *disposal pump* finds a pump described so. It only suggests, and joins nothing. `?scheme=` compares one identifier scheme only, `?prefix=` leaves out the start of an identifier that nobody writes down, such as `northfield/`, `?class=` (repeatable) keeps some [classes](../explanation/ontology.md#classes), and `?limit=` (5). |
| `GET /api/ns/<ns>/entities` | `{total, entities: [{id, kind, class, interfaces, name, attributes, sources, records, conflicts}]}`. `class` is the [class](../explanation/ontology.md#classes) its kind declares, or null. `interfaces` names the [interfaces](../explanation/ontology.md#interfaces) the thing has. `?kind=`, `?class=`, `?interface=`, `?q=` (names, keys, identifiers, attributes; every word somewhere, in any order), `?source=`, `?limit=` (100), `?offset=`. |
| `GET /api/ns/<ns>/entities/<id>` | One entity with `members` (its records), `conflicts` (each source's value), `overrides`, `former_ids`, and its `relations`. `values` says where each value comes from: `{field: {source, value, said}}`, with `source: hand` for one set by hand, and `said` for what every source says of it. `taken_away` lists the relations a source says and a person took away. `signals` says which thing gives each signal of each interface it has: `{interface: {signal: [{id, kind, name}]}}`, the first 100, or an empty list when nothing does. A merged id returns the winner with `requested`. |
| `PUT /api/ns/<ns>/entities/<id>/overrides` `{fields: {field: value}, by}` | Sets values on the entity that win over every source; `null` removes one. Returns the entity. The same as an [edit](#edits) with one `set`. |
| `GET /api/ns/<ns>/entities/<id>/impact` | What a failure of the entity would reach, along the relations the ontology marks with [`impact`](../explanation/ontology.md#impact): `{root, direction, relation_types, entities, truncated}`, nearest first, each entity with its `depth` and the relation type it was reached `via`. `?direction=downstream` (the default) or `upstream` (whose failure would reach it), `?depth=` (1 to 12, default 6), `?at=<ISO date>`. |
| `GET /api/ns/<ns>/entities/<id>/neighbors` | `{root, entities, relations, kind_info}` (each kind's `label`, `color` and `class`) within `?depth=` (1 to 6) hops, `?type=`, `?direction=in|out|both`, `?at=<ISO date>`. |

## Hierarchies

A hierarchy is declared in the [ontology](../explanation/ontology.md#hierarchies). Each route takes `?at=<ISO date>`
for the tree as it was then. Where a hierarchy is named, `-`, or no name, means the physical one; `?type=part_of`
walks any relation types instead (child to parent, comma-separated). A thing is listed and counted once under each
parent, however many sources put it there; `GET /api/ns/<ns>/relations` has each source's own.

| Method and path | Returns |
|---|---|
| `GET /api/ns/<ns>/hierarchies` | `{hierarchies: [{name, physical, label, description, relations, direction, single_parent, contains, max_depth, kinds, where, nodes, edges, roots, depth, outside, problems, by_rule}]}`. `outside` is `{<kind>: {outside, total}}`: of the kinds that sit under something here, how many things have no place in it. |
| `GET /api/ns/<ns>/hierarchies/<name>/check` | `{stats, outside, total, by_rule, problems: [{rule, entity, kind, name, parents, detail}]}`. `rule` is `parents`, `parent_kind`, `orphan`, `cycle` or `depth`. `?limit=`. |
| `GET /api/ns/<ns>/hierarchies/<name>/tree` | `{hierarchy, label, relations, direction, kind_info, roots}`: the tops, or with `?root=<ref>` that one thing. Each node has `id, kind, name, records, sources, via`, `children_total` and `kinds` (its children counted by kind), `children` `?depth=` (0 to 12) levels down and `?limit=` per node, and `more` (those not listed). `?nodes=` lists about that many things at most, nearest the top first; a node whose children don't fit has them counted, not listed. A node already shown higher up (a second parent) is marked `seen` and not opened again. |
| `GET /api/ns/<ns>/map` | Everything that has [a place](../explanation/ontology.md#places), as a GeoJSON `FeatureCollection` in WGS 84 that other map programs can read. Each feature has its thing's `id`, and the properties `name`, `kind`, `label` and `color`, which are those of its [sort](../explanation/ontology.md#sorts) or else of its kind, and `in`, the nearest thing above it that has a place too, in the [physical hierarchy](../explanation/ontology.md#hierarchies). Beside the features are `bbox`; `links`, each `[<id>, <id>]`: a failure of the first reaches the second, or something in it; `of`; and `problems`, the places that can't be read, as `{entity, name, why}`. `?of=<id>` (up to 1,000, repeated or with commas between) says in `of` which placed thing each is or is in, or null. |
| `GET /api/ns/<ns>/hierarchies/<name>/path?ref=<ref>` | `{hierarchy, entity, paths}`: each path from a top down to the thing, every step with `id, kind, name` and the relation (`via`) that holds it. Two parents give two paths. |
| `GET /api/ns/<ns>/entities/<id>/tree` / `.../path` | The same, from an entity; `?hierarchy=` picks one. |

## Relations and the graph

| Method and path | Body | Returns |
|---|---|---|
| `POST /api/ns/<ns>/relations` | `{source, replace, relations: [{type, from, to, key, attributes, valid_from, valid_to, confidence}]}` | `{added, updated, unchanged, removed, written}`: a relation sent again as it was is `unchanged`. `written` counts the whole batch. `ended` counts those that a full load no longer has and that stay with an end date, for a type with [`history`](../explanation/ontology.md#history); it is left out when there are none. |
| `GET /api/ns/<ns>/relations` | | `{total, relations}` with each end's entity, kind and name. A relation a person corrected has `corrected`: `{by, at, said}`, where `said` is what its source says. `?entity=`, `?type=`, `?at=<ISO date>`. |
| `DELETE /api/ns/<ns>/relations/<id>` | | Removes one, until its source sends it again. To take it away for good, make an [edit](#edits) with `unrelate`. |
| `GET /api/ns/<ns>/graph` | | `{entities, relations}`: the whole namespace, `?kind=`, `?type=`, `?at=`. |

## Edits

An edit is what a person changes by hand: it holds over every source and through every load, and one call takes it
back. See [Keep it up to date](../how-to/maintain.md).

| Method and path | Body | Returns |
|---|---|---|
| `POST /api/ns/<ns>/edits` | `{changes: [...], by, why, dry_run}` | Makes every change, or none: `{id, changes, warnings, resolve}`, where `changes` says what each did. With `dry_run: true` it changes nothing and says what would happen. `id` is `null` when everything was so already. At most 20,000 changes. |
| `GET /api/ns/<ns>/edits` | | `{total, edits: [{id, at, by, why, changes, undone, undone_by}]}`, newest first. `?limit=` (100), `?offset=`. |
| `DELETE /api/ns/<ns>/edits/<id>?by=` | | Takes the whole edit back: `{undone, resolve}`. Refused when something it changed was changed again since; the message names the later edit. |
| `GET /api/ns/<ns>/retired` | | `{retired: [{id, kind, name, at, by, why, edit, attributes, relations, records, still_sent}]}`: the things people retired. `still_sent` lists the records a source still has. |
| `GET /api/ns/<ns>/fields?kind=<kind>` | | `{fields: [{field, used, values}]}`: the attributes in use on a kind, most used first, with their common values. `?relation=<type>` for a relation type's. |

Each change is one of these. `thing`, `from` and `to` are any [reference](../explanation/index.md#relations), and
`relation` is an id or `{source, key}`.

| `do` | With | What it does |
|---|---|---|
| `set` | `thing`, `fields: {field: value}` | Values that win over every source. `null` gives the sources' value back. |
| `add` | `kind`, `name`, `attributes`, `identifiers`, `key` | A thing no source knows. An identifier lets a source's record join it later. |
| `relate` | `type`, `from`, `to`, `attributes`, `valid_from`, `valid_to` | A relation no source says. A type between kinds the ontology doesn't allow is refused. |
| `correct` | `relation`, `attributes`, `valid_from`, `valid_to` | Other attributes or dates, over what the source says. |
| `unrelate` | `relation` | Takes away a relation that isn't so. |
| `restore` | `relation: {source, key}` | Gives a relation back as its source says it. |
| `retire` | `thing`, `parts` (default `true`) | Retires a thing that is gone for good, with its [parts](../explanation/ontology.md#parts). |

## Review and history

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/ns/<ns>/suggestions` | | `{suggestions: [{a, b, score, reasons, a_name, b_name, ...}]}`. |
| `GET /api/ns/<ns>/review` | | The [review queue](../how-to/review.md#the-review-queue): `{total, open, sort, facets, items}`. Filters `?kind=`, `?source=`, `?identifier=`, `?match=same|similar`, `?band=high|medium|low`, `?min_score=`, `?max_score=`; `?sort=score|uncertain|impact|oldest`; `?limit=`, `?offset=`. Each item adds to a suggestion each side's `kind`, `sources` and `records`, the `degree` (records and relations at stake), its `band` and `since` (when it opened). `facets` counts the queue by `band`, `kind`, `identifier` and `source`, each with the other filters applied. |
| `GET /api/ns/<ns>/review/changes?since=<seq>` | | `{changes: [{seq, at, change, a, b, key, score, a_name, b_name, kind, band}]}`, oldest first: `change` is `open` or `close`, and a close has a `reason` (`joined`, `kept_apart`, `changed`, `no_longer_suggested`) and its `cause`. For a [work system to follow](../how-to/review.md#follow-the-queue-from-a-work-system). `?limit=`. |
| `GET /api/ns/<ns>/scoring` | | With probabilistic scoring, the fitted prior and each identifier's weights. |
| `POST /api/ns/<ns>/decisions` | `{a, b, same, by, why}` | Records a decision and resolves again. With `same: true`, `entity` is the result. |
| `POST /api/ns/<ns>/decisions` | `{decisions: [{a, b, same, by, why}], by, why}` | Several decisions, then one resolve: `{ids, resolve}`. If one is wrong, none is recorded. |
| `POST /api/ns/<ns>/entities/<id>/split` | `{record, by, why}` | Splits one record off the entity, apart from each of its others: `{id, record, entity, rest, resolve}`. `entity` is the record's now, and `rest` lists the others' (more than one when only that record held them together). |
| `GET /api/ns/<ns>/decisions` | | Every decision, with the entity each side is in now. A split is one decision for each other record; they share the `split` id, which is `null` on the rest. |
| `DELETE /api/ns/<ns>/decisions/<id>` | | Undoes one: `{removed, resolve}`. Any decision of a split takes the whole split back, with its id in `split`. |
| `GET /api/ns/<ns>/issues` | | Refused joins (with the reason), relation ends that name no entity and broken hierarchy rules. `?type=refused,dangling,hierarchy` keeps some. |
| `GET /api/ns/<ns>/events?since=<seq>` | | Mints, merges, splits and retirements, oldest first, for a client to follow. Each has the entity's `kind` and `name`, the `records` behind it (up to five, with `record_count`), and its `cause`: a sync, a source's records, a decision, an edit, the ontology. A mint with `returned: true` is a retired entity whose record came back. `?type=merge,split` keeps those types; `?entity=<ref>` only one entity's history (a former id or a record works too). The same events go out on Relay when `relay.url` is set ([Events on Relay](configuration.md#events-on-relay)). |
| `GET /api/ns/<ns>/export` | | The ontology, records, relations, decisions, overrides and crosswalk, and which entity each removed record was (`gone`), for when it comes back. What people changed by hand is under `edits`, `set_aside`, `retired` and `corrections`. |
| `GET /api/ns/<ns>/export?format=<f>` | | The namespace in another tool's format: `crosswalk.csv`, `entities.csv`, `entities.jsonl`, `relations.csv`, `graphml` or `neo4j` (a zip). See [Export and import](cli.md#export-and-import). |
| `POST /api/ns/<ns>/import` | an export | Loads it into an empty namespace, keeping the entity ids. All or nothing: a failed import leaves the namespace empty. |

## The Python client

`lattice.client.Lattice` wraps the routes above for connectors written in Python:

```python
from lattice.client import Lattice

lt = Lattice("http://lattice.lan:8095", "crm", token=os.environ["LATTICE_TOKEN"])
lt.put_ontology(yaml.safe_load(open("ontology.yaml")))
lt.sync([{"source": "crm", "records": records, "relations": relations}])   # full sets, one resolve
acme = lt.lookup("domain=acme.example")              # one id, or None
lt.neighbors(acme, depth=2)
lt.decide("crm:0031x", "billing:C-2207", same=True, by="review")
```

It has a method for every route: `info`, `ontology`, `ontology_yaml`, `ontology_report`, `interfaces`, `sources`, `records`,
`record`, `entities`, `entity`, `lookup`, `lookup_all`, `lookup_many`, `match`, `neighbors`, `impact`, `relations`, `graph`, `hierarchies`,
`hierarchy_check`, `tree`, `path`, `suggestions`, `queue`, `queue_changes`, `decisions`,
`scoring`, `issues`, `events`, `edits`, `retired`, `fields` and `export` read; `put_ontology`, `put_records`, `delete_record`, `put_relations`,
`delete_relation`, `sync`, `resolve`, `decide`, `decide_many`, `split`, `undecide`, `set_overrides`, `edit`, `undo_edit` and `import_` write; `service` reads `/api/`. The
[command line](cli.md) is built on it.

An error from Lattice raises `LatticeError`, with `.status`.

## The UI's deep links

`#entities`, `#e/<id>`, `#graph`, `#suggestions`, `#issues`, `#ontology` and `#events`. The namespace is the one
picked in the header (remembered per browser).
