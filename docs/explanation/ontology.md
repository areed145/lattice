# The ontology

Lattice has no ontology of its own. Each namespace has one, written by its clients, which says what its words
mean: which kinds of thing exist, how they relate, which identifiers match, and which source to believe. Every key
is optional; an empty ontology is valid.

`PUT /api/ns/<ns>/ontology` sets it (JSON, or YAML with `Content-Type: application/yaml`), and so does an
`ontology_file` in the [config](../reference/configuration.md). The Ontology tab shows it next to what the
namespace actually uses. Two complete examples are in the repository:
[`examples/crm/ontology.yaml`](https://github.com/areed145/lattice/blob/HEAD/examples/crm/ontology.yaml) (people,
organizations and accounts) and
[`examples/plant/ontology.yaml`](https://github.com/areed145/lattice/blob/HEAD/examples/plant/ontology.yaml)
(an asset register).

```yaml
label: Plant
strict: true
kinds:
  tag:       {label: Tag, description: A position in the process}
  equipment: {label: Equipment, color: "#5b8fe0"}
relations:
  installed_at: {label: Installed at, from: [equipment], to: [tag], dated: true}
identifiers:
  tag_key: {match: exact, normalize: [upper, alnum]}
  serial:  {match: exact, normalize: [trim, upper], unique: true}
  description: {match: similar, normalize: [lower, collapse], threshold: 0.9}
fields:
  manufacturer: {priority: [sap, maximo, jde]}
source_priority: [sap, maximo, jde]
```

## Keys

| Key | Shape | What it is |
|---|---|---|
| `label`, `description` | text | What the page calls the namespace. |
| `strict` | bool | `true`: a record with an undeclared kind or identifier scheme, or a relation of an undeclared type, is refused. Default `false`: anything is accepted, and the undeclared are listed. |
| `kinds` | `{kind: {label, description, color, class, sorts, implements}}` | What entities can be. The color is used on the graph and the map. `sorts` tells things of one kind apart; see [Sorts](#sorts). `class` says which of four classes the kind is; see [Classes](#classes). `implements` says which interfaces its things have; see [Interfaces](#interfaces). |
| `interfaces` | `{name: {label, description, signals, verbs}}` | What a thing reports and can be told to do, whatever its kind. See [Interfaces](#interfaces). |
| `relations` | `{type: {label, description, from, to, dated, hierarchy, impact, part, history}}` | How entities relate. `from` and `to` list the kinds allowed at each end (none: any); a relation that breaks them is accepted and reported by `GET .../ontology/report`. `hierarchy: true` makes the type a tree of its own; see [Hierarchies](#hierarchies). `impact: upstream` or `downstream` says which way a failure travels; see [Impact](#impact). `part: true` says the thing it points from is a part of the thing it points at, and `part: [entity]` that things of those kinds are; see [Parts](#parts). `history: true` keeps what a source no longer sends, with an end date; see [History](#history). |
| `hierarchies` | `{name: {...}}` | Relation types that form trees, and the rules each tree keeps. See [Hierarchies](#hierarchies). |
| `identifiers` | `{scheme: {...}}` | How records name what they describe. See below. |
| `fields` | `{field: {priority: [sources], conflicts: false}}` | Which source wins for one attribute (and for `name` and `kind`). `conflicts: false`: sources may differ on this field without it being listed as a conflict. |
| `source_priority` | `[sources]` | The order for every field without its own. |
| `sources` | `{source: {identity_only, values}}` | What one source's records may say. See [Sources](#sources). |
| `scoring` | `{model, suggest_above, auto_join}` | How suggestions are scored. See [Scoring](#scoring). |

## Classes

Kinds are each namespace's own words, so a client that serves many namespaces can't know them all. `class` says what sort of
thing a kind is, in words that are the same in every namespace:

```yaml
kinds:
  room:    {label: Room, class: place}
  well:    {label: Well, class: equipment}
  tag:     {label: Reading, class: reading}
  route:   {label: Route, class: group}
```

| Class | What it is |
|---|---|
| `place` | Where things are: a house, a room, a field. |
| `equipment` | Something that does a job and can fail, hardware or software: a freezer, a server, a well. |
| `reading` | One thing measured or set, about a place or equipment: a temperature, whether a door is open. |
| `group` | Things that belong together for a reason other than where they are: a route. |

A kind that is none of these, such as a customer, has no class. Lattice refuses any other word, gives the class with each entity
and each kind, and lists by it (`GET .../entities?class=place`). It draws no conclusion from it.

## Sorts

Things of one kind can differ in what a person wants to see at once: a line that carries water and one that carries gas. `sorts` names them
and gives each a color, by what the thing's attributes say:

```yaml
kinds:
  line:
    label: Pipeline
    color: "#8d8780"
    sorts:
      - {label: Gas line, color: "#2fae66", where: {service: [gathering, trunk]}}
      - {label: Water line, color: "#2f8fe0", where: {service: [water]}}
```

The first whose `where` fits is the thing's sort. `where` is as it is for an [interface](#interfaces). Without one that fits, a thing has its
kind's label and color. `GET .../map` gives both for each thing. Rules, relations and matching go by the kind, whatever the sort.

## Interfaces

A kind is one namespace's word for a thing. An interface says what a thing reports and can be told to do, so a client
can work with a kind it has never seen:

```yaml
interfaces:
  lockable:
    label: Can be locked
    signals:
      locked: {label: Lock, values: {locked: Locked, unlocked: Unlocked}}
    verbs:
      lock:   {label: Lock}
      unlock: {label: Unlock}
  gas_lifted:
    label: Gas lifted
    signals:
      tubing_pressure: {label: Tubing pressure, unit: psig}
    verbs:
      set_injection: {label: Set the injection rate}
kinds:
  entity:
    implements:
      lockable: {where: {domain: [lock]}}
  well:
    implements:
      gas_lifted:
        signals:
          tubing_pressure: {relation: part_of, where: {attribute: [tubing_p]}}
```

| Key | What it is |
|---|---|
| `interfaces.<name>` | `label`, `description`, `signals` and `verbs`. |
| `signals.<name>` | What a thing with the interface reports: `label`, `description`, `unit`, and `values`, the label for each value of a state. |
| `verbs.<name>` | What it can be told to do: `label` and `description`. |
| `kinds.<kind>.implements` | The interfaces things of the kind have: a list, or a mapping of each to its terms, `where` and `signals`. |
| `implements.<name>.where` | `{attribute: [values]}`: only things whose attributes have one of the values have the interface. Without it, every thing of the kind does. A value with its unit, as `{value, unit}`, counts by its `value`. A list or any other mapping never fits. |
| `implements.<name>.signals` | Which related thing gives a signal: `relation` is the type that goes from that thing to this one, and `where` picks among them by attribute. A signal not listed is the thing's own value. |

An entity carries the `interfaces` it has, in lists, on its own, among neighbors and in an impact, and `GET .../entities?interface=lockable` lists by one,
across kinds. One entity in full also has `signals`: which thing gives each. `GET .../interfaces` lists what is declared,
how many things have each, and which of those have nothing to give a signal, such as a well with no pressure tag. That is
listed for someone to look at; nothing is refused for it.

In YAML, `on`, `off`, `yes` and `no` mean true and false, so put quotes around them: `values: {"on": "On", "off": "Off"}`.

Lattice names signals and verbs and finds the things. It holds no value and runs no verb: values are Sigint's, and
commands are Helm's.

## Hierarchies

Some relations form a tree: a part in a system in a site, a subsidiary under its parent, a team in a department. A
hierarchy names the relation types that make one, and the rules it keeps:

```yaml
hierarchies:
  physical:
    label: Physical
    relations: [part_of, located_in]   # child -> parent
    max_depth: 6
    kinds:
      unit:   {parents: [site], required: true}
      system: {parents: [unit]}
      part:   {parents: [system, part], required: true}
```

| Setting | Default | What it does |
|---|---|---|
| `relations` | (required) | The relation types that make the tree. Several can share one, such as `part_of` for parts and `located_in` for equipment. |
| `direction` | `up` | `up`: the relation goes from child to parent. `down`: from parent to child. |
| `single_parent` | `true` | A thing sits in one place in the tree. |
| `contains` | `true` | What is under a thing is in it or belongs to it. Say `false` for a tree of something else, such as what flows to what: a well isn't part of the sales meter its gas ends at. Lattice treats both alike. Those who read it go by this when they ask what a thing is part of, or what is near it. |
| `max_depth` | none | No thing deeper than this many levels below a top. |
| `kinds.<kind>.parents` | any | The kinds a thing of this kind may sit under. |
| `kinds.<kind>.required` | `false` | A thing of this kind must have a parent. |
| `where` | every relation | `{attribute: [values]}`: only relations whose own attributes have one of the values count. With several attributes, each must match. |
| `label`, `description` | | What the terminal and the page call it. |

`where` is for a relation type that says several things. A home's `connects_to` can be a cable, a backup or a cloud
service, with the relation's `connection` attribute saying which. This keeps the wiring, which the console's Tree tab
then [draws as a map](../reference/console.md#tree):

```yaml
hierarchies:
  network:
    label: Network
    relations: [connects_to, runs_on]
    where: {connection: [ethernet, wi-fi, runs on]}
    single_parent: false          # a server with two uplinks is no mistake
    contains: false               # what is on a switch isn't in it
```

One hierarchy of a namespace is its physical one, which says what is part of what: the first in the ontology that contains and has
a single parent, or else the first that contains. `GET .../hierarchies` marks it with `physical: true`. A client that shows one, or asks what a thing is in,
takes that one, so list it before the others: equipment before routes and lease gates.

A call that leaves the name out (`-`) gets the physical one too. Only an ontology with several hierarchies, none of which contains, has none to give, and then the
call has to name one.

A relation type with `hierarchy: true` is a hierarchy of its own, named after the type, with the defaults and no
kind rules.

Rules are checked, not enforced. Lattice keeps every relation a source sends, and lists what breaks a rule as an
issue of type `hierarchy`: two parents, a parent of a kind that can't hold it, no parent where one is required, a
cycle, or too many levels. Each issue names the source of the relation, because that's where the fix belongs.
`GET .../hierarchies` gives each tree's size and problem count, and `GET .../hierarchies/<name>/check` lists the
problems.

The tree follows entities, not records: a relation's ends are stored as the entities they resolve to, and indexed,
so the tree and path routes answer in milliseconds on a million records, and follow every merge and split. With `at`, they
use the relations of that day. See [The console](../reference/console.md#tree) and
[HTTP API](../reference/api.md#hierarchies).

## Places

Where a thing is on the Earth is an attribute like any other: a source can send it, and a person can
[set it by hand](../how-to/maintain.md). The ontology declares nothing for it.

| Attribute | What it is |
|---|---|
| `geometry` | A [GeoJSON](https://www.rfc-editor.org/rfc/rfc7946) geometry, as an object or its text: a point, a line, an area, or several of one (`Point`, `LineString`, `Polygon` and the `Multi` form of each) |
| `latitude`, `longitude` | For a thing that is a point and has no `geometry` |

```json
{"type": "Point", "coordinates": [-103.3512, 31.9478]}
```

Positions are longitude first and then latitude, in degrees of WGS 84, which is what GPS gives and GeoJSON requires. Many shapefiles are
in another system, such as feet of a state plane. Whoever loads one converts it first, and Lattice says so when a number can't
be a longitude or a latitude. A shape has at most 10,000 positions.

`GET .../map` serves every shape, with what is inside what, and what depends on what by the relations with `impact`. What is
inside what comes only from the [physical hierarchy](#hierarchies), so a pad isn't in the gate it is reached through. A thing without a
place is where the nearest thing above it is, so a sensor in a room needs none. Another hierarchy that contains counts there only when the
physical one says nothing. A place that
can't be read is listed under `problems`, and refuses nothing.

Where a home is, is personal. Anyone who may read a namespace can read the places in it.

## Impact

Some relations carry trouble: when a panel loses power, so does the freezer on it. `impact` says which way, by which
side the thing the relation points at (its `to` end) is on:

```yaml
relations:
  powered_by: {label: Powered by, impact: upstream}     # a freezer powered_by a panel: the panel is upstream
  flows_to:   {label: Flows to, impact: downstream}     # a well flows_to a separator: the separator is downstream
  located_in: {label: Located in}                       # no impact: a room doesn't break what is in it
```

`GET .../entities/<id>/impact` then walks those relations, whatever mix of types and directions they are: downstream
for what a failure would reach, upstream for whose failure would reach here. Only relations valid now count, or those
of a day with `at`.

Lattice says what is connected and which way, and stops there. Whether something has failed, and what to do about it,
belongs to the clients: Sigint uses the walk to mark an alarm as the consequence of one upstream, and Dispatch to say
what a case affects.

## Parts

A device can be several things in Lattice: a light, its beacon and its signal sensor. `part: true` on a relation type
says that what it points from is a part of what it points at, and goes when that goes:

```yaml
relations:
  entity_of:  {label: Entity of, part: true}     # a light entity_of a device
  located_in: {label: Located in}                # a device isn't a part of its room
```

[Retiring](../how-to/maintain.md#retire-what-is-gone) the device then retires its parts, and theirs. A part that is
also a part of something that stays is left alone, until that is retired too. A relation that has ended doesn't count.

Mark only relations where this holds: if rooms point at floors with a `part: true` type, retiring a floor retires its
rooms. When one type holds both, list the kinds that are parts (a thing with no kind is then never one):

```yaml
relations:
  part_of: {label: Part of, from: [entity, area], to: [device, floor], part: [entity]}     # rooms stay when a floor goes
```

## History

Many sources send only what is so now. When a pump is swapped, the next full load has the new pump at the place and says
nothing of the old one. `history: true` on a relation type keeps what was so before:

```yaml
relations:
  installed_at: {label: Installed at, from: [equipment], to: [position], dated: true, history: true}
```

| A full load | Without `history` | With it |
|---|---|---|
| no longer has a relation | It is deleted. | It ends, and stays. The end is the day the one that took its place started, or today. |
| has a new one with no start date | It has none, as if it had always been so. | It starts today if the source already had one of the type for the thing at either end. The first one known has no start, because nobody said. |
| has one again that had ended | The old one is written over. | It gets a second period, beside the first. If it says the same start date as before, the first one goes on: the load between had missed it. |
| has another thing under the same key | The old one is written over. | The old one ends, and the new one starts. |

A source can also send every period itself, with or without keys of its own. Dates that a source sends win. A relation that started today and is gone again in a load of the same day is deleted, as a
mistake. To take away one that was never true, deleting it at the source isn't
enough: make an [edit](../reference/api.md#edits) with `unrelate`. Only a full load
(`replace: true`) ends what it leaves out. Its counts say how many `ended`, and so does a dry run's.

To see a thing as it was, add `?at=<ISO date>` to its relations, neighbors, tree or path. See
[Swap a machine and keep both histories](../how-to/swap-equipment.md).

## Identifiers

| Setting | Default | What it does |
|---|---|---|
| `match` | `exact` | `exact`: the same value joins records. `suggest`: the same value raises a suggestion. `similar`: values within `threshold` raise a suggestion. `lookup`: never matched, only used to find an entity. |
| `normalize` | `[trim]` | Steps applied to a value before it's compared: `trim`, `lower`, `upper`, `alnum` (letters and digits only), `collapse` (runs of spaces to one), `digits`, or `[pattern, replacement]` (a regular expression). |
| `unique` | `false` | A thing has one value: a match between two sides whose values don't overlap (two serial numbers) is refused and reported. A record that lists several values (a device with two network cards, both MACs) says they belong together, so either joins it. |
| `across_kinds` | `false` | Match records of different kinds too. |
| `threshold` | `0.88` | For `similar`: the lowest difflib ratio that counts as close. Every pair of values is considered, however many there are; filters that can't miss a close pair keep that fast. |

A scheme nobody declared matches `exact`, trimmed. Declare a scheme as `suggest` or `lookup` when a shared value
doesn't prove two records are one thing: a name, or an IP address that moves.

Lattice doesn't parse identifiers. A domain grammar (Fuzer's tag parser that reads `OSB-20-PT1001A`,
`OSB.20PT1001A.PV` and `27PT1001A_PV` as one key) belongs in the client, which sends the canonical key as the
identifier. `normalize` only covers the simple cases.

## Sources

Some sources speak their own dialect, and some only say *which* thing a record is about. `sources` tells Lattice,
so the golden record stays clean and review isn't flooded with differences that aren't real.

```yaml
sources:
  maximo:
    values:                                   # Maximo's words, in the register's
      criticality: {"1": A, "2": B, "3": C}
      status: {OPERATING: active, DECOMMISSIONED: decommissioned}
  ner: {identity_only: true}                  # mentions found in log text
fields:
  log_entry: {conflicts: false}               # expected to differ; not worth a look
```

| Setting | What it does |
|---|---|
| `values` | `{field: {source value: value}}`. The source's value is read in the register's words before anything else: before priority picks a winner, and before conflicts are listed. `OPERATING` from Maximo and `active` from SAP are then the same value, not a conflict. |
| `identity_only` | The source links records to things and says nothing about them. Its name and kind are used only where no other source gives one (so a mention that links to nothing keeps its own name), its attributes only while it's the entity's only source, and it's never part of a conflict. |

The mapping changes how values are read, not what's stored: each record keeps what its source sent.

## Scoring

By default (`model: rules`), each piece of weak evidence scores a pair on its own: a shared `suggest` value is 0.9,
a close `similar` value between 0.6 and 0.9. That's simple to follow, but it can't tell a person from a namesake:
two records with the same name score the same, whether they also share a phone and a birth date or disagree on
both.

With `model: probabilistic`, each pair gets one **match probability**, worked out from all its evidence at once,
for and against. This is the Fellegi-Sunter model, the standard one for record linkage.

```yaml
scoring:
  model: probabilistic     # rules (the default) or probabilistic
  suggest_above: 0.05      # leave out pairs less likely than this (default 0.05)
  auto_join: 0.99          # join pairs at least this likely (default: never)
```

For every identifier scheme that both sides have, the pair either **agrees** (they share a normalized value), is
**close** (`similar` schemes: within the threshold), or **disagrees**. Each outcome has a weight: positive is
evidence that the two are one thing, negative that they aren't. The weights add up to the probability.

- **How often unrelated things agree** comes from comparing random pairs in the namespace. Sharing a rare value
  is worth more than sharing a common one, value by value: a birth date half the records have counts for little.
- **How often the same thing agrees** starts from a fixed belief (matches mostly agree) and learns from the
  decisions people make. Every **Same thing** teaches the model what real matches look like in this data.
- `lookup` schemes count as evidence too, and a rare shared `lookup` value (one held by five entities or fewer)
  is enough to raise a pair. `exact` schemes count when they disagree.

The model is fitted again on every resolve, from the namespace's own data: there's nothing to train ahead of time,
and nothing leaves Lattice. The console's Ontology tab (or `GET /api/ns/<ns>/scoring`) shows the weights it's using.

!!! warning "auto_join is a decision"
    With `auto_join`, every suggestion at or above it is joined, as a "same" decision by `lattice (auto_join)` with
    the probability and the weights in its `why`. It shows in the decisions list like anyone's. Undoing one records
    "different" in its place, so the next resolve doesn't join the pair again. A join that would bring together what someone decided is different
    isn't made: the pair waits in the queue. Leave it off until review shows the
    scores at the top are always right.

## Changing it

Setting an ontology resolves the namespace again at once, so tightening a scheme from `exact` to `suggest` splits
the entities it had joined (each split is in the history, and the bigger side of each keeps its id).
