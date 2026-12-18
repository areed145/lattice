# Command line

`lattice` runs the service, and works with a running one from a terminal: check an ontology before you apply it,
load a source from a file, look things up, and settle suggested matches.

```bash
lattice serve                                    # the service (a bare `lattice` does the same)
lattice status                                   # what's in it
lattice ontology check ontology.yaml             # try an ontology on the data, changing nothing
lattice sync data/ --dry-run                     # what a folder of sources' full sets would change
lattice sync data/                               # send them all, then resolve once
lattice accept --source ner --kind tag           # settle the clear matches by rule
lattice review                                   # and the rest one at a time
lattice tui                                      # or all of it full-screen
```

| Command | What it does |
|---|---|
| `serve` | Runs the service. |
| `about` | Shows the banner and version. |
| `status` | The version, whether writes need a token, each namespace's counts, and when each source last synced. |
| `ontology show` | Draws the ontology in force: kinds, relations, identifiers, hierarchies and sources, with what the data uses. `--yaml` prints the document. |
| `ontology graph` | Draws the schema: each hierarchy's kinds from the top down, then every kind with the relations leaving it, and any the ontology doesn't allow. |
| `ontology check [FILE]` | Tries an ontology file on a copy of the namespace and reports. With no file, reports on the current one. |
| `ontology apply FILE` | Sets the ontology, and resolves the namespace again. |
| `push records SOURCE FILE` | Sends records from JSON, JSON Lines, YAML or CSV. |
| `push relations SOURCE FILE` | The same, for relations. |
| `sync DIR` | Sends a folder of sources' full sets (one file per source), then resolves once. `--dry-run` shows what would change first. |
| `resolve` | Resolves the whole namespace again. |
| `find [TEXT]` | Searches entities by name, `--kind` or `--source`. |
| `show REF` | One entity: its values, conflicts, records and relations. |
| `neighbors REF` | The entities around one, through its relations, drawn as a tree. `--at DATE` uses the relations of that day. |
| `tree [REF]` | What sits under a thing in a [hierarchy](../how-it-works/ontology.md#hierarchies), a few levels down. With no ref, from the tops. |
| `path REF` | Where a thing sits: its parents up to the top of a hierarchy. |
| `hierarchies [NAME]` | Each hierarchy's size and broken rules; with a name, its problems. Exits `1` when a rule is broken. |
| `queue` | The [review queue](../workflows/review.md#the-review-queue): open suggestions, filtered and sorted, with counts. `--changes` lists pairs as they open and close. |
| `review` | Walks through the queue and records each answer. With `--joins`, checks joined entities instead. |
| `tui` | A full-screen terminal UI: the queue with single-key answers, the hierarchy tree, neighbors and the ontology. |
| `suggestions` | Lists pairs that may be one thing, with their evidence (`queue` adds filters and counts). |
| `accept` | Answers "same thing" for every suggestion that fits a rule (`--source`, `--kind`, `--identifier`, `--match`, `--min-score`), at once. |
| `scoring` | Shows what each identifier's agreement is worth, with [probabilistic scoring](../how-it-works/ontology.md#scoring). |
| `same A B` / `different A B` | Records a decision. |
| `split REF RECORD` | Splits a record off an entity it doesn't belong to. |
| `decisions` / `decisions undo ID` | Lists decisions, or takes one back. |
| `decisions import FILE` | Records decisions from a file, such as an old system's alias list. |
| `set REF field=value` | Sets an entity's value by hand, overriding every source. `--clear field` removes it. |
| `delete record SOURCE:KEY` / `delete relation ID` | Deletes one record or relation. |
| `export [-f FORMAT] [-o FILE]` | Saves the namespace: a backup, or a format other tools read. |
| `import FILE` | Loads a backup into an empty namespace, keeping its ids. |
| `issues` | Lists refused joins, relations that point at nothing and broken hierarchy rules. `--type` picks some. |
| `events [--since N] [--type T] [--entity REF] [-f]` | Prints the history: what moved, what it is, and why. With `-f` keeps printing new events. |

`lattice <command> --help` lists each command's options.

## Connecting

Every command but `serve` and `about` talks to a running Lattice over its [HTTP API](../reference/api.md), so it
works the same against your laptop or a server.

| Option | Environment | Default |
|---|---|---|
| `--url` | `LATTICE_URL` | `http://localhost:8095` |
| `--token` | `LATTICE_TOKEN` | none (reads work, writes need it if the server has one) |
| `-n`, `--namespace` | `LATTICE_NAMESPACE` | the only namespace, if there is just one |

The options go before the command or after it. A `REF` is anything that names one entity: its id, a record
(`erp:EQ-1001`) or an identifier (`serial=SN-40123`).

Reads take `--json` to print the API's own JSON instead of a table, for `jq` and scripts. `events --json` prints
one event per line, so `events -f --json` can feed another program.

Exit codes: `0` done, `1` something to look at (`ontology check` found problems, or a `REF` names no entity, or
more than one), `2` a usage error, an error from Lattice, or Lattice can't be reached.

## Run the service

```bash
LATTICE_DATA_DIR=./data lattice serve
```

| Setting | Option | Environment | Default |
|---|---|---|---|
| Config file | `--config` | `LATTICE_CONFIG` | `/etc/lattice/config.yaml` |
| Data directory | `--data-dir` | `LATTICE_DATA_DIR` | `/var/lib/lattice` |
| Address | `--host` | | `0.0.0.0` |
| Port | `--port` | `PORT` | `8095` |
| API token | | `LATTICE_TOKEN` (or the name in `auth.token_env`) | none |

Options win over the config file, and the config file wins over the environment. In a terminal, the service opens
with a banner, then logs one line saying where it listens and where its data is:

![The lattice banner: a truss L in box characters beside LATTICE in figlet letters, shading from steel to violet](../assets/cli/banner.svg)

!!! note "Logs stay clean"
    The banner is printed only when standard output is a terminal, so systemd, Docker and other log collectors get
    just the log lines. `NO_COLOR` turns the colors off in a terminal.

!!! warning "No token, open writes"
    Without `$LATTICE_TOKEN`, the start-up line says so: anyone who can reach the port can write. Set a token
    before Lattice listens anywhere but your own machine. See [Configuration](configuration.md).

`lattice status` shows the same from the outside, with what each namespace holds. For one namespace (the only one,
or the one `-n` names), it also lists each source: its records and relations, when it last synced, and what that
sync changed. A source that hasn't synced for a day is marked **stale** (`--stale HOURS` sets the limit), the sign
of a connector that stopped.

![lattice status: one namespace with its counts, then each source with its records, relations, last sync and changes](../assets/cli/status.svg)

If `$LATTICE_NAMESPACE` names a namespace that doesn't exist yet, `status` says so and lists the others.

## Check an ontology

`ontology check FILE` copies the namespace into memory, applies the file to the copy, and reports. Nothing on the
server changes. It lists every kind, relation type and identifier scheme the data uses, marks what the file doesn't
declare, and compares the entity, suggestion and issue counts with today's.

![lattice ontology check: the kinds table with vendor not declared, and the problem it causes with strict on](../assets/cli/ontology-check.svg)

It exits `1` when it finds a problem, so it can gate an ontology change in CI:

```bash
lattice ontology check ontology.yaml && lattice ontology apply ontology.yaml
```

## Load a source from a file

`push records` and `push relations` send a file as one source's batch, the same as a connector's
`POST /records`. JSON can be a list or `{"records": [...]}`; JSON Lines is one per line; `-` reads standard input.

In CSV, the columns `key`, `kind`, `name`, `source` and `observed_at` are the record's fields. A column named
`id.<scheme>` is an identifier, and any other column (or `attr.<name>`) is an attribute. Empty cells are left out.

```text
key,kind,name,id.serial,id.asset_tag,manufacturer
EQ-1001,equipment,Chilled water pump 1,SN-40123,AT-0042,Acme
```

For relations, the fields are `type`, `from`, `to`, `key`, `valid_from`, `valid_to` and `confidence`.

`--replace` makes the file the source's full set, so its records that aren't in the file are removed. Because a
failed export looks like an empty one, `--replace` refuses an empty file, and a file with fewer than half the
records the source has now (`--min-ratio` sets the share). Pass `--force` when the source really shrank.

For a first load of several sources, `--no-resolve` on each and one `lattice resolve` at the end is faster. Better
still, use `sync`.

## Sync a folder of sources

A connector that exports files usually writes one per source. `lattice sync DIR` sends them all as each source's
full set, then resolves once.

| File | Holds |
|---|---|
| `<source>.json` or `.yaml` | `{"records": [...], "relations": [...]}`. A key that's there replaces that part of the source; a missing key leaves it alone, so a file without `relations` never removes any. |
| `<source>.csv` or `.jsonl` | Records. |
| `<source>.relations.csv` or `.jsonl` | Relations. |

`--dry-run` works out what the sync would do and changes nothing: what each source would add, update and remove,
and which ids would be minted (shown as `new-1`, `new-2`...), merged, split or retired, with their names. Use it on
a first load, and whenever a connector changes.

![lattice sync --dry-run: each source's changes, the entity count before and after, and the ids that would move](../assets/cli/homelab-sync-dry.svg)

Like `push --replace`, a sync refuses a source whose records would fall below half of what it has now
(`--min-ratio`), because a broken export looks like a shrunken one; a dry run says so and exits `1`. `--force`
sends it anyway. `--only SOURCE` syncs one file of the folder.

A sync that changes nothing says so, and doesn't resolve:

![lattice sync with nothing changed: every source says no change](../assets/cli/homelab-resync.svg)

## Look things up

`find` searches, `show` opens one entity, and `neighbors` follows its relations (`--depth`, `--type`,
`--direction`).

![lattice show: an entity's values with a manufacturer conflict, its two records and three relations](../assets/cli/show.svg)

An amber dot marks a value the sources disagree on, with each source's value after it.

## Hierarchies

When the ontology declares a [hierarchy](../how-it-works/ontology.md#hierarchies), `tree` and `path` walk it.
`-H NAME` picks one when there are several; `--type part_of` walks any relation types instead, declared or not.
`--at DATE` uses the relations of that day.

```bash
lattice path pi:OSB.20PT2001B.PV                 # where it sits, from the top down
lattice tree sap:FL/OSB-20 --depth 2 --limit 6   # what's under it, the rest counted by kind
lattice tree                                     # from the tops
lattice hierarchies                              # size and broken rules of each
lattice hierarchies physical                     # one's problems, listed
```

A thing with two parents shows two paths, and appears twice in a tree, the second time marked. Both read stored,
indexed relation ends, so they answer in milliseconds on a million records. Broken rules are also listed by
`lattice issues --type hierarchy`.

## Review matches

`lattice queue` lists the [review queue](../workflows/review.md#the-review-queue): every open suggestion, surest
first, with counts by confidence band, kind, identifier and source. Its filters narrow it, and `queue` and `review`
both take them (in `lattice tui`, `/` sets them):

| Option | Keeps |
|---|---|
| `--kind KIND` | pairs of this kind (a side with no kind, such as a mention, counts) |
| `--source SOURCE` | pairs with a record from this source on either side |
| `--identifier SCHEME` | pairs suggested by this identifier |
| `--match same\|similar` | pairs whose evidence is an equal value, or a close one |
| `--band high\|medium\|low` | one confidence band (high ≥ 0.9, medium ≥ 0.7) |
| `--min-score` / `--max-score` | pairs scoring in that range |
| `--sort` | `score` (surest first), `uncertain` (nearest an even chance), `impact` (most records and relations at stake) or `oldest` |

`lattice queue --changes --since N` lists pairs as they opened and closed, each close with its reason, and `-f`
keeps printing them. That's how a work system follows the queue; see
[Review](../workflows/review.md#follow-the-queue-from-a-work-system).

`lattice review` walks through the queue, best first. Each pair shows
both sides next to each other, with the identifiers that are the evidence in green and differing values in amber.

![lattice review: two boilers side by side, their shared description highlighted, and the prompt](../assets/cli/review.svg)

| Key | Answer |
|---|---|
| `s` | Same thing: they join. |
| `d` | Different: they stay apart for good. |
| `k` | Skip: ask again next time. |
| `u` | Undo the last answer, and show that pair again. |
| `q` | Quit. |

When you join two things that disagree on a value (a name, a manufacturer), review lists each source's value and
asks which one wins. Your pick is set on the entity as an override, so it holds through later syncs and wins over
the ontology's source priorities. Press Enter to keep the value those priorities chose, or pass `--no-pick` to skip
these questions.

Each answer is a decision, stored by `--by` (your user name by default) with `--why` (default `lattice review`).
Undo takes back the decision and any value you picked with it. After the last pair, review offers one more undo
before it ends. `--min-score` leaves out weaker pairs and `--limit` stops after that many answers. With
[probabilistic scoring](../how-it-works/ontology.md#scoring), each pair shows its match probability and the weight of
each piece of evidence, and `--uncertain` puts the hard cases first: the pairs nearest an even chance. Review needs a
terminal; in a script, use `suggestions --json` with `same` and `different`:

```bash
lattice same erp:EQ-1005 inventory:INV-5540 --why "same nameplate"
lattice decisions                       # newest first, with ids
lattice decisions undo 7
```

### Full-screen

`lattice tui` is the same work in one keyboard-driven screen, with four tabs:

| Key | Does |
|---|---|
| `1` | The review queue, with both sides of the selected pair below it. |
| `2` | The hierarchy tree: `→` opens a level, `←` closes it, `h` switches hierarchy. The selected thing and its path show on the right. |
| `3` | The selected thing's neighbors, grouped by relation: `→` opens the next hop, Enter on a thing shows it. |
| `4` | The ontology, drawn. |
| `s` / `d` / `k` / `u` | In the queue: same, different, skip, undo. |
| `/` | Filter the queue: `kind=person band=medium source=crm` (a bare word is a kind). |
| `o` | Change the queue's order. |
| `g` / `n` | Go to any thing by reference; show the selected thing's neighbors. |
| `r` / `?` / `q` | Reload, list every key, quit. |

Answers are decisions by `--by` (your user name by default), with the reason `lattice tui`.

### Many answers by rule

On a big first load, many suggestions have the same answer. `lattice accept` answers "same thing" for every
suggestion that fits a rule, in one go, and resolves once:

| Option | Keeps pairs |
|---|---|
| `--source S` | where one side is only source `S`'s records: a mention not linked yet, a new shop account |
| `--kind K` | of kind `K` (a side with no kind, such as a mention, counts) |
| `--identifier SCHEME` | suggested by that identifier |
| `--match same` or `similar` | whose evidence is an equal value, or a close one |
| `--min-score X` | scoring at least `X` |

The options combine, and `accept` needs at least one. A pair is joined only when it is one side's single best
match and the other side's best: several mentions may join one tag, but a mention with two equally good tags is a
choice, and stays for `lattice review`. `--dry-run` lists the pairs first.

![lattice accept: the mention and tag pairs it would join, and the ones it leaves for review](../assets/cli/fuzer-accept.svg)

Each answer is an ordinary decision (`--why` defaults to `lattice accept`), so `lattice decisions undo` takes one
back.

### Wrong joins

`lattice review --joins` goes the other way: it walks through entities that hold more than one record and whose
sources disagree, most disagreements first. Each one lists its records, numbered, with the values in conflict.

![lattice review --joins: a pump's two records, numbered, with the manufacturer and name they disagree on](../assets/cli/review-joins.svg)

| Key | Answer |
|---|---|
| `k` | Keep together: the join is right. |
| `x N` | Split record `N` off: it isn't this thing. |
| `u` | Undo the last split. |
| `q` | Quit. |

A split is a "different" decision between that record and the rest of the entity, the same as **Not this thing**
on the page, so it holds through every later sync. `--all` includes entities whose sources agree, and `--kind` and
`--source` narrow the list. Outside review, `lattice split REF RECORD` does the same for one record:

```bash
lattice split serial=SN-40123 cmms:P-17 --why "different pump, same tag"
```

`lattice issues` lists the joins Lattice refused and the relations that point at nothing:

![lattice issues: a refused join and a relation end that names no entity](../assets/cli/issues.svg)

### Decisions from elsewhere

When pairs were already matched somewhere else, `decisions import` records them all at once. The file is CSV, JSON
or JSON Lines, with `a`, `b` and `same` (`true`/`false`, `yes`/`no` or `same`/`different`), and optionally `by`
and `why`. Every row that fails is listed, and the command exits `1` if any did.

```text
a,b,same,why
erp:EQ-1003,inventory:INV-5531,yes,old alias list
```

### Values by hand

`lattice set REF field=value ...` sets values on an entity, the same as an override over the API. They win over
every source and carry over when the entity merges. `--clear field` removes one, so the sources' value is back.
Numbers, `true`/`false` and JSON lists are kept as such.

## Export and import

`lattice export` saves a namespace to standard output, or to `-o FILE`. The format comes from `-f`, or from the
file's name, and is `json` otherwise.

| Format | What it holds | Read by |
|---|---|---|
| `json` | Everything: ontology, records, relations, decisions, overrides, and the ids. | `lattice import`, for a backup or a move |
| `crosswalk.csv` | One row per record: `source`, `key` and its `entity`. | Any system that stores Lattice ids next to its own keys |
| `entities.csv` | One row per entity: its values, sources, and `id.<scheme>` columns. | Spreadsheets, BI tools, `lattice push` |
| `entities.jsonl` | The same, one JSON object per line, with conflicts. | Data pipelines, `jq` |
| `relations.csv` | One row per relation between two entities. | Spreadsheets, BI tools |
| `graphml` | The graph: entities as nodes, relations as directed edges. | Gephi, yEd, NetworkX, Cytoscape |
| `neo4j` | A zip of `nodes.csv` and `relationships.csv`. | `neo4j-admin database import` |

```bash
lattice export -o crm-backup.json
lattice export -o crm-crosswalk.csv
lattice export -o crm.graphml
lattice export -f entities.jsonl | jq -r 'select(.conflicts | length > 0) | .name'
```

In the Neo4j files, every node has the label `Entity` plus its kind in PascalCase (`pump_station` becomes
`PumpStation`), and relation types are in UPPER_SNAKE_CASE (`located_in` becomes `LOCATED_IN`).

`lattice import FILE` loads a `json` export into a namespace that has no records yet, and keeps every entity id, so
links to the old server still resolve. The same formats are at `GET /api/ns/<ns>/export?format=...`.

## Follow the history

```bash
lattice events --since 120               # what happened after event 120
lattice events --type merge,split        # only joins and splits
lattice events --entity serial=SN-40123  # one thing's history, former ids included
lattice events -f --json | my-consumer   # keep following, one JSON event per line
```

Each line has the id, its kind and name, the records behind it, and what caused it: a sync, a source's records, a
decision and who made it, an override, or the ontology.

![lattice events: new and retired ids with their kind, name and records, each caused by a sync](../assets/cli/homelab-events.svg)
