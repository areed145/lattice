# Command line: the console or headless

There are two ways to run Lattice, and the `lattice` command starts either:

| You want | Run | What you get |
|---|---|---|
| To work with it by hand | `lattice` | The [keyboard console](console.md): see what's in it, clear the review queue, search and correct entities, browse hierarchies and neighbors, read the ontology, issues and history |
| To leave it running | `lattice serve` | Headless: the [HTTP API](api.md) and the [page](screens.md) |
| To script a step | `lattice sync`, `push`, `ontology check`, ... | The few steps a pipeline or a cron job runs without a person |

Everything that used to be a one-shot command for a person (`status`, `find`, `show`, `tree`, `queue`, `review`,
`same`, `different`, `split`, `set`, `issues`, `decisions` and the rest) is a tab or a key in the console. Anything
else a program needs is in the [HTTP API](api.md) or the Python client, `lattice.client.Lattice`.

![lattice --help](../assets/cli/help.svg)

## The console

```bash
lattice                                          # on $LATTICE_URL, else http://localhost:8095
lattice --url https://lattice.example.com -n plant
lattice --by alice --refresh 10 --no-splash
```

| Option | Environment | What it does |
|---|---|---|
| `--url URL` | `LATTICE_URL` | Lattice's address (default `http://localhost:8095`) |
| `--token TOKEN` | `LATTICE_TOKEN` | API token, for the decisions and values the console writes |
| `-n`, `--namespace NAME` | `LATTICE_NAMESPACE` | Which namespace to open (default: the first; `N` switches) |
| `--by NAME` | | Who is deciding, stored on every decision (default: your user name) |
| `--refresh 30` | | Seconds between automatic refreshes of Home, the issues and History (`0` for never) |
| `--tab NAME` | | Open on this tab: `home`, `things`, `tree`, `review`, `ontology` or `history` |
| `--no-splash` | | Skip the banner at launch |

It's built on [Textual](https://textual.textualize.io), runs in any terminal and over SSH, and talks to Lattice
over its HTTP API, so it works the same against your laptop or a server. `lattice serve` also serves it [in the
browser](console.md#in-the-browser), at `/`. [The console](console.md) page walks
through every tab and key.

![The console: home](../assets/cli/console-home.svg)

## Headless: the service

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

`lattice serve` is the only command that doesn't need a running Lattice: it is one. The Docker image and the
systemd unit run it.

Options win over the config file, and the config file wins over the environment. In a terminal, the service opens
with a banner, then logs one line saying where it listens and where its data is:

![The Lattice banner: the plotting board (chalk nodes joined by lines on a violet grid, a violet hub, a yellow link pill and a violet lamp) beside LATTICE in figlet letters, shading from steel to violet](../assets/cli/banner.svg)

!!! note "Logs stay clean"
    The banner is printed only when standard output is a terminal, so systemd, Docker and other log collectors get
    just the log lines. `NO_COLOR` turns the colors off in a terminal.

!!! warning "No token, open writes"
    Without `$LATTICE_TOKEN`, the start-up line says so: anyone who can reach the port can write. Set a token
    before Lattice listens anywhere but your own machine. A config file that sets `auth.protect_reads: true` or lists
    `auth.clients` doesn't start without one. See [Configuration](configuration.md).

The console's Home tab shows the same from the outside, with what each namespace holds and when each source last
synced. A source that hasn't synced for a day is marked **stale**, the sign of a connector that stopped.

## Scripting commands

| Command | What it does |
|---|---|
| `sync DIR` | Sends a folder of sources' full sets (one file per source), then resolves once. `--dry-run` shows what would change first. |
| `push records SOURCE FILE` | Sends records from JSON, JSON Lines, YAML or CSV. |
| `push relations SOURCE FILE` | The same, for relations. |
| `resolve` | Resolves the whole namespace again (after `push --no-resolve`). |
| `ontology check [FILE]` | Tries an ontology file on a copy of the namespace and reports. With no file, reports on the current one. Exits `1` on a problem. |
| `ontology apply FILE` | Sets the ontology, and resolves the namespace again. |
| `ontology show` | Prints the ontology in force as YAML (`--json` for JSON), to edit and check in. The console's Ontology tab draws it. |
| `accept` | Answers "same thing" for every suggestion that fits a rule (`--source`, `--kind`, `--identifier`, `--match`, `--min-score`), at once. |
| `events [--since N] [--type T] [--entity REF] [-f]` | Prints the history: what moved, what it is, and why. `--queue` prints review pairs opening and closing instead. `-f` keeps following. |
| `export [-f FORMAT] [-o FILE]` | Saves the namespace: a backup, or a format other tools read. |
| `import FILE` | Loads a backup into an empty namespace, keeping its ids. `--decisions` records a list of decisions instead. |

`lattice <command> --help` lists each command's options.

### Connecting

The scripting commands take the same connection options as the console (`--url`, `--token`, `-n`), before the
command or after it. With one namespace, `-n` can be left out. A `REF` is anything that names one entity: its id, a
record (`erp:EQ-1001`) or an identifier (`serial=SN-40123`).

They take `--json` to print the API's own JSON instead of a table, for `jq` and scripts. `events --json` prints one
event per line, so `events -f --json` can feed another program.

Exit codes: `0` done, `1` something to look at (`ontology check` found problems, a dry run would be refused, a
decision in an imported file failed), `2` a usage error, an error from Lattice, or Lattice can't be reached.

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

## Many answers by rule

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
choice, and stays for the console's [review queue](console.md#review). `--dry-run` lists the pairs first.

![lattice accept: the mention and tag pairs it would join, and the ones it leaves for review](../assets/cli/fuzer-accept.svg)

Each answer is an ordinary decision (`--why` defaults to `lattice accept`), so `z` on the console's
[History](console.md#history) tab takes one back.

## Decisions from elsewhere

When pairs were already matched somewhere else, `lattice import --decisions FILE` records them all at once. The file is CSV, JSON
or JSON Lines, with `a`, `b` and `same` (`true`/`false`, `yes`/`no` or `same`/`different`), and optionally `by`
and `why`. Every row that fails is listed, and the command exits `1` if any did.

```text
a,b,same,why
erp:EQ-1003,inventory:INV-5531,yes,old alias list
```

## Edit by hand

`lattice edit` changes things and relations by hand, one at a time or from a CSV file. What it changes holds over every
source and through every load. [Keep it up to date](../how-to/maintain.md) walks through each job.

```bash
lattice edit set scada:W-104 route=R7                        # field=null gives the sources' value back
lattice edit set --file routes.csv --dry-run                 # a thing column, then a column for each field
lattice edit add pump "Spare transfer pump" status=spare --identifier serial=SN40123
lattice edit relate located_in scada:W-104 pads:P-12
lattice edit relate --file moves.csv                         # type, from, to, and optionally dates and attributes
lattice edit correct 118 port=7 --valid-from 2026-12-01      # a relation, by its id
lattice edit unrelate 118 119
lattice edit retire lt-9b147690ac --why "taken off the network"
lattice edit retired                                         # what people retired, and what a source still sends
lattice edit list
lattice edit undo 12
```

| Option | What it does |
|---|---|
| `--dry-run` | Changes nothing, and says what would change: for `retire`, the parts and relations that go too. |
| `--why TEXT` | A note kept with the edit. |
| `--by NAME` | Who is changing it (default: your user name). |
| `--file FILE` | For `set`, `relate` and `retire`: a CSV file with one change a row, made as one edit. An empty cell leaves that value alone. If one row is wrong, nothing changes. |
| `--no-parts` | For `retire`: leaves the thing's [parts](../explanation/ontology.md#parts). |
| `--json` | The API's answer. |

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
lattice events --queue --since 40 -f     # review pairs opening and closing
```

Each line has the id, its kind and name, the records behind it, and what caused it: a sync, a source's records, a
decision and who made it, an override, or the ontology.

![lattice events: new and retired ids with their kind, name and records, each caused by a sync](../assets/cli/homelab-events.svg)

`events --queue` lists review pairs as they opened and closed instead, each close with its reason. That's how a
work system follows the queue; see [Review](../how-to/review.md#follow-the-queue-from-a-work-system).
