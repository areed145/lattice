# HTTP API

Everything is JSON. A namespace's routes are under `/api/ns/<ns>`. Writes need `Authorization: Bearer <token>` when
a token is configured (a client's token only for its own namespaces), and a body that is JSON (or YAML, where noted). An error is `{"error": "..."}` with 400 (bad
input), 401 (no or wrong token), 403 (a token for other namespaces, or read-only), 404 (no such namespace, record or entity) or 415 (a body that isn't JSON or YAML).

## References

Wherever a route takes a thing, it takes a reference: an entity id (`lt-3f9a0c2b1d`; a merged id follows to the
winner), a record (`<source>:<key>`, such as `sap:10004711` or `crm:0031x/a`), or an identifier (`<scheme>=<value>`,
such as `serial=SN40123`, normalized as the ontology says). In JSON, `{"entity": ...}`, `{"source": ..., "key": ...}`
and `{"scheme": ..., "value": ...}` work too.

## Service

| Method and path | Returns |
|---|---|
| `GET /` | The UI. |
| `GET /healthz` | `ok`. |
| `GET /api/` | `{name, version, config, namespaces: [{name, label, description, entities}], you}`: only the namespaces the caller can read, and `you` (the token's client name, or `admin`) when tokens are on. |

## Namespace and ontology

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/ns/<ns>` | | `{name, ontology, sources, entities, records, relations, suggestions, issues}`: counts and the sources that have written. |
| `PUT /api/ns/<ns>` | `{ontology}` | Creates the namespace (and sets its ontology). |
| `GET /api/ns/<ns>/ontology` | | The ontology. `?format=yaml` for YAML. |
| `PUT /api/ns/<ns>/ontology` | the ontology, JSON or YAML | Sets it and resolves again. 400 lists every problem. |
| `GET /api/ns/<ns>/ontology/report` | | Kinds, relation types and schemes in use, which are declared, and relations whose ends break their type's `from`/`to`. |

## Records

| Method and path | Body | Returns |
|---|---|---|
| `POST /api/ns/<ns>/records` | `{source, replace, records: [...]}` | `{added, updated, unchanged, removed, resolve}`. `?resolve=false` skips resolving (then `POST .../resolve` once at the end). |
| `GET /api/ns/<ns>/records` | | `{total, records}`. `?source=`, `?limit=` (500), `?offset=`. |
| `GET /api/ns/<ns>/records/<source>/<key>` | | One record, with the entity it resolved to. An old key from `previous_keys` works. |
| `DELETE /api/ns/<ns>/records/<source>/<key>` | | Removes it and resolves again. |
| `GET /api/ns/<ns>/sources` | | `[{source, records, relations, last_sync, last_update, last_counts}]`. `last_sync` is when the source last sent records or relations, even if nothing changed; `last_update` when one of its records last changed; `last_counts` what its last sync of each changed. |
| `POST /api/ns/<ns>/sync` | `{sources: [{source, records, relations}], dry_run, force, min_ratio}` | Several sources' full sets at once, then one resolve. A key that's there replaces that part of the source; a missing one leaves it alone. Returns `{sources: {source: {records, relations}}, resolve}`, each with added, updated, unchanged and removed. A source whose records would fall below `min_ratio` (default 0.5) of what it has is refused unless `force`. With `dry_run: true` nothing changes, and the answer says what would: `{sources, entities: {now, after}, events, changes, refused, shrinks}`, where `changes` lists each id that would be minted (as `new-1`, `new-2`...), merged, split or retired. |
| `POST /api/ns/<ns>/resolve` | `{cause}` (optional) | Resolves again: `{entities, changed, events, issues}`. The cause is kept with the events. |

A record is `{source, key, kind, name, identifiers, attributes, observed_at, previous_keys}`; see
[records](../how-it-works/index.md#records). With `replace: true`, the batch is the source's full set.

## Entities and lookups

| Method and path | Returns |
|---|---|
| `GET /api/ns/<ns>/lookup?ref=<ref>` | `{ref, entities: [ids]}`. `?scheme=&value=` works too. An identifier several entities share returns them all. |
| `POST /api/ns/<ns>/lookup` `{refs: [...]}` | `{entities: {ref: id, null, or [ids]}}`, for many at once. |
| `GET /api/ns/<ns>/entities` | `{total, entities: [{id, kind, name, attributes, sources, records, conflicts}]}`. `?kind=`, `?q=` (names, keys, identifiers, attributes), `?source=`, `?limit=` (100), `?offset=`. |
| `GET /api/ns/<ns>/entities/<id>` | One entity with `members` (its records), `conflicts` (each source's value), `overrides`, `former_ids`, and its `relations`. A merged id returns the winner with `requested`. |
| `PUT /api/ns/<ns>/entities/<id>/overrides` `{fields: {field: value}, by}` | Sets values on the entity that win over every source; `null` removes one. Returns the entity. |
| `GET /api/ns/<ns>/entities/<id>/neighbors` | `{root, entities, relations}` within `?depth=` (1 to 6) hops, `?type=`, `?direction=in|out|both`. |

## Relations and the graph

| Method and path | Body | Returns |
|---|---|---|
| `POST /api/ns/<ns>/relations` | `{source, replace, relations: [{type, from, to, key, attributes, valid_from, valid_to, confidence}]}` | `{added, updated, unchanged, removed, written}`: a relation sent again as it was is `unchanged`. `written` counts the whole batch. |
| `GET /api/ns/<ns>/relations` | | `{total, relations}` with each end's entity, kind and name. `?entity=`, `?type=`, `?at=<ISO date>`. |
| `DELETE /api/ns/<ns>/relations/<id>` | | Removes one. |
| `GET /api/ns/<ns>/graph` | | `{entities, relations}`: the whole namespace, `?kind=`, `?type=`, `?at=`. |

## Review and history

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/ns/<ns>/suggestions` | | `{suggestions: [{a, b, score, reasons, a_name, b_name, ...}]}`. |
| `GET /api/ns/<ns>/scoring` | | With probabilistic scoring, the fitted prior and each identifier's weights. |
| `POST /api/ns/<ns>/decisions` | `{a, b, same, by, why}` | Records a decision and resolves again. With `same: true`, `entity` is the result. |
| `POST /api/ns/<ns>/decisions` | `{decisions: [{a, b, same, by, why}], by, why}` | Several decisions, then one resolve: `{ids, resolve}`. If one is wrong, none is recorded. |
| `GET /api/ns/<ns>/decisions` | | Every decision, with the entity each side is in now. |
| `DELETE /api/ns/<ns>/decisions/<id>` | | Undoes one. |
| `GET /api/ns/<ns>/issues` | | Refused joins (with the reason) and relation ends that name no entity. |
| `GET /api/ns/<ns>/events?since=<seq>` | | Mints, merges, splits and retirements, oldest first, for a client to follow. Each has the entity's `kind` and `name`, the `records` behind it (up to five, with `record_count`), and its `cause`: a sync, a source's records, a decision, an override, the ontology. `?type=merge,split` keeps those types; `?entity=<ref>` only one entity's history (a former id or a record works too). |
| `GET /api/ns/<ns>/export` | | The ontology, records, relations, decisions, overrides and crosswalk. |
| `GET /api/ns/<ns>/export?format=<f>` | | The namespace in another tool's format: `crosswalk.csv`, `entities.csv`, `entities.jsonl`, `relations.csv`, `graphml` or `neo4j` (a zip). See [Export and import](../getting-started/cli.md#export-and-import). |
| `POST /api/ns/<ns>/import` | an export | Loads it into an empty namespace, keeping the entity ids. |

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

It has a method for every route: `info`, `ontology`, `ontology_yaml`, `ontology_report`, `sources`, `records`,
`record`, `entities`, `entity`, `lookup`, `lookup_all`, `lookup_many`, `neighbors`, `relations`, `graph`, `suggestions`, `decisions`,
`scoring`, `issues`, `events` and `export` read; `put_ontology`, `put_records`, `delete_record`, `put_relations`,
`delete_relation`, `sync`, `resolve`, `decide`, `decide_many`, `undecide`, `set_overrides` and `import_` write; `service` reads `/api/`. The
[command line](../getting-started/cli.md) is built on it.

An error from Lattice raises `LatticeError`, with `.status`.

## The UI's deep links

`#entities`, `#e/<id>`, `#graph`, `#suggestions`, `#issues`, `#ontology` and `#events`. The namespace is the one
picked in the header (remembered per browser).
