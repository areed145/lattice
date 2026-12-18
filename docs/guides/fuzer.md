# Asset register guide

Fuzer's oil and gas asset register at two facilities, Osprey B (OSB) and Kestrel (KES), fused from seven sources.
By the end, every tag, piece of equipment, well and drawing has one id, the physical graph connects them, the
mentions in operator logs link to what they name, and the systems that keep work orders and time series can resolve
their references.

| Source | What it knows |
|---|---|
| `sap` | Functional locations (facilities, systems, tags, wells, warehouses) and the equipment installed at them, with dates |
| `maximo` | Locations and assets: serials and, for most, the SAP equipment number |
| `jde` | The fixed asset register: descriptions, some serials, cost |
| `pi` | Historian points for instrument tags |
| `pid` | What a P&ID reader pulls from the drawings: tags, the drawing each is on, the process lines |
| `ec` | Energy Components: wells, with their UWI |
| `ner` | Mentions Fuzer's named entity recognition finds in operator log entries |

Fuzer keeps its tag grammar and its NER. It sends a canonical `tag_key` (`OSB20P2001A`) as an identifier, so
Lattice only compares keys. A mention is a record with no kind: a tag key when the grammar could read one, a
facility-qualified description when it couldn't. Linking a mention is resolving it.

```bash
cd examples/usecases/fuzer
export LATTICE_NAMESPACE=plant
```

## 1. Onboard

### The ontology

The plant ontology declares seven kinds, five relation types with the kinds allowed at each end, and identifier
rules: `tag_key`, `serial` and the SAP equipment number match exactly, a description matches when it's 90% alike,
and `fields` say whose value wins (SAP's manufacturer over Maximo's spelling). Three settings keep review short
in a register this size:

```yaml title="ontology.yaml (excerpt)"
identifiers:
  tag_key: {match: exact, normalize: [upper, alnum], unique: true}   # one per tag
fields:
  name: {priority: [sap, maximo, ec, pid, pi, jde], conflicts: false}
sources:
  maximo:
    values:
      criticality: {"1": A, "2": B, "3": C}
      status: {OPERATING: active, DECOMMISSIONED: decommissioned}
  ner: {identity_only: true}
```

| Setting | What it does |
|---|---|
| `unique: true` on `tag_key` | A tag has one key, so two records with different keys are different tags. Lattice stops suggesting that two pumps with similar descriptions might be one. |
| `conflicts: false` on `name` | The P&ID names a tag `20-P-2001A` and SAP `Oil export pump a`. Both are right, so a different name isn't counted as a disagreement in `review --joins`. |
| `sources.maximo.values` | Maximo writes criticality as `1` and status as `OPERATING`. The mapping turns them into SAP's `A` and `active`, so they agree instead of conflicting. |
| `ner: {identity_only: true}` | A log mention says which thing it's about and nothing about the thing. Its label, confidence and log entry never reach the golden record. |

See [the ontology](../how-it-works/ontology.md#sources) for every key.

### Apply it, with strict off

```bash
sed -i 's/^strict: true/strict: false/' ontology.yaml
lattice ontology apply ontology.yaml
```

![lattice ontology apply](../assets/cli/fuzer-apply.svg)

### Preview and send the first sync

```bash
lattice sync data/01-first --dry-run
```

![lattice sync --dry-run](../assets/cli/fuzer-first-dry.svg)

The dry run lists what would be minted, biggest first: the tags every source knows come to the top, with the
records behind each. Two joins would be refused; the issues below say why.

```bash
lattice sync data/01-first
```

![lattice sync](../assets/cli/fuzer-first-sync.svg)

392 records became 170 entities on keys alone. Tags join across SAP, Maximo, PI and the P&ID on `tag_key`;
equipment joins on serial and SAP number.

### Read the ontology report

![lattice ontology check](../assets/cli/fuzer-report.svg)

The `(none)` row is the mentions that haven't linked to anything yet. A mention takes the kind of what it links to,
so this row shrinks as review goes on. Any other **not declared** row is a connector sending something the
ontology doesn't know: fix it before going live.

### Read the issues

![lattice issues](../assets/cli/fuzer-issues.svg)

One Maximo asset, `A-77133`, carries pump A's serial and pump B's SAP equipment number. Both are `unique`, so
Lattice refuses to join it either way and lists both refusals. Joining on one would mean ignoring the other.

| Refusal | The truth | What to do |
|---|---|---|
| `jde:880226` and `maximo:A-77133` | Pump A's asset and pump B: different things | Say so in review (step 3) |
| `maximo:A-77133` and `sap:EQ/10004721` | Both pump B | Fix the serial in Maximo; the next sync joins them |

The other two break the physical hierarchy's rules, next.

### Read the hierarchy

The ontology says the physical tree is `part_of`, and what each kind may hang under: a tag under a system or another
tag (an instrument under its pump), always; a system under a facility. `lattice hierarchies` checks those rules
against what the sources sent:

```bash
lattice hierarchies
```

![lattice hierarchies](../assets/cli/fuzer-hierarchies.svg)

The same two problems are in the issue list above:

- **Two parents.** The P&ID reader hangs pump B's pressure transmitter on pump A as well as on pump B: a leader line
  read to the wrong pump. SAP and PI both put it under pump B. A tag sits in one place, so this is the reader's
  error to fix.
- **No parent.** Maximo has a location called `TEST LOCATION DO NOT USE`, which no system holds. It goes away when
  Maximo deletes it.

Rules are checked, not enforced: Lattice keeps both relations and lists the break, so nothing a source sends is lost
while it's being fixed.

### Go live, and bring the known decisions

```bash
sed -i 's/^strict: false/strict: true/' ontology.yaml
lattice ontology apply ontology.yaml
```

![Strict on](../assets/cli/fuzer-live.svg)

`lattice ontology show` draws what's now in force, with what the data uses next to each part:

![lattice ontology show](../assets/cli/fuzer-ontology.svg)

`lattice ontology graph` draws the schema: the physical hierarchy's kinds from the top down, then every kind with
the relations leaving it and how many there are. A relation the ontology doesn't allow would show in red.

![lattice ontology graph](../assets/cli/fuzer-schema.svg)

Fuzer already knew some answers before Lattice: a must-link for JDE's record of the spare pump, and a cannot-link
between pump A's asset and pump B. Bring them over as decisions, so nobody is asked again:

```yaml title="known.yaml"
- {a: jde:880590, b: sap:EQ/10004910, same: true, why: "must-link: JDE's spare pump record"}
- {a: jde:880226, b: sap:EQ/10004721, same: false, why: "cannot-link: pump A's asset is not pump B"}
```

```bash
lattice decisions import known.yaml --by migration
```

![lattice decisions import](../assets/cli/fuzer-known.svg)

`decisions import` also reads CSV and JSON, so an old system's alias table loads the same way.

## 2. Discover

### The next sync

```bash
lattice sync data/02-next-week --dry-run
```

![lattice sync --dry-run, a week later](../assets/cli/fuzer-sync-dry.svg)

Twenty new log mentions, and one SAP record changed. The ten mentions with no tag key would be minted, each named
by what the log entry said; the rest link to their tag by key without minting anything.

```bash
lattice sync data/02-next-week
```

![lattice sync, a week later](../assets/cli/fuzer-sync.svg)

A heater's SAP functional location was renumbered. SAP sends the record's old key in `previous_keys`, so the
entity keeps its id, and the former tag key as a second `tag_key`, so Maximo, the P&ID and old log entries still
link to it.

```bash
lattice events --since 171 --limit 14
```

![lattice events](../assets/cli/fuzer-events.svg)

Each mention is its own entity until it links: by tag key on its own, or by description through review. The event
shows the words the log used ("gas compresor A"), which is how you tell a typo from a new thing.

A month later, export pump A fails and the spare is installed in its place, a flare knock-out drum is
decommissioned, and a test location is deleted from Maximo. The guide sends that sync the same way
(`lattice sync data/03-next-month`).

### Look at one thing

```bash
lattice find 20-P-2001A
lattice show maximo:LOC/OSB/20/P-2001A
```

![lattice find](../assets/cli/fuzer-find.svg)

Both facilities have a `20-P-2001A`, so `find` returns two tags: Osprey B's and Kestrel's. The tag key starts with
the facility, which keeps them apart.

![lattice show](../assets/cli/fuzer-show.svg)

Osprey B's export pump A position: three records, one value per field, and its relations. Maximo sends status
`OPERATING` and criticality `1`; the ontology maps them to SAP's `active` and `A`, so they agree and `show` has
nothing to flag. `installed_at` is dated: the failed pump's installation closed on the day the
spare's opened.

![lattice neighbors](../assets/cli/fuzer-neighbors.svg)

`neighbors` draws a tree: each relation type and direction, then the things at the end of it.

### Where it sits

`lattice path` gives a thing's place in the hierarchy, from the facility down. Pump B's pressure transmitter has two,
because of the P&ID reader's extra relation:

```bash
lattice path pi:OSB.20PT2001B.PV
```

![lattice path](../assets/cli/fuzer-path.svg)

`lattice tree` goes the other way: what sits under a thing, a few levels down, with the rest counted by kind. The
transmitter shows under both pumps, the second time marked:

```bash
lattice tree sap:FL/OSB-20 --depth 2 --limit 6
```

![lattice tree](../assets/cli/fuzer-tree.svg)

Both read stored, indexed relation ends, so they answer in milliseconds on a register of a million records.

### Status

![lattice status](../assets/cli/fuzer-status.svg)

228 suggestions: mostly mentions waiting to link by description, and JDE assets, which have no tag key. Three
issues: the refused join, counted both ways, and the transmitter with two parents (the test location was retired
with this sync). The sources table shows what the last sync did to each: `ner` added 28 mentions, the P&ID lost two
tags.

## 3. Review

### Accept the clear ones by rule

Most of the 228 are a log mention and the tag it names, with the same description. Accept those by rule rather
than one at a time. `lattice accept` joins the pairs that fit the rule *and* are each other's clear best match;
anything ambiguous is left for review. Try it with `--dry-run` first:

```bash
lattice accept --source ner --kind tag --dry-run
```

![lattice accept --dry-run](../assets/cli/fuzer-accept-dry.svg)

`--source ner` means one side comes only from `ner`; `--kind tag` means the pair is a tag (a mention has no kind
yet, shown as `—`). Each line says why it matched. A mention that names two tags equally well isn't the clear best
match for either, so it stays among the 40 or so left for review. The list looks right, so run it:

```bash
lattice accept --source ner --kind tag
```

![lattice accept](../assets/cli/fuzer-accept.svg)

26 pairs joined as one batch of decisions, stored with your name and the reason `lattice accept`, so
`lattice undo` takes any of them back. 58 suggestions are left. Other rules narrow by `--identifier`,
`--match same` (equal values only) or `--min-score`; check each against a dry run, because a rule that's wrong
once is wrong at scale.

### The review queue

```bash
lattice queue --limit 6
```

![lattice queue](../assets/cli/fuzer-queue.svg)

The queue is every open suggestion, surest first, with how it splits: by confidence band, by kind, by the identifier
that suggested it and by source. Filter and sort it to work one slice at a time. Here, the equipment pairs with the
most records and relations at stake first:

```bash
lattice queue --kind equipment --sort impact --limit 6
```

![lattice queue, a slice](../assets/cli/fuzer-queue-slice.svg)

`--sort uncertain` puts the pairs nearest an even chance first, and `--sort oldest` the ones open longest.
`lattice review` takes the same filters.

!!! note "Who works the queue is not Lattice's business"
    The queue says which identity questions are open, how sure Lattice is, and what each is about. Assigning them to
    people, due dates and reminders belong to a work system that reads `GET /review` or follows
    `GET /review/changes` (see [step 4](#follow-the-queue-from-a-work-system)).

### Answer the rest

```bash
lattice review
```

![lattice review](../assets/cli/fuzer-review.svg)

Or work it full-screen. `lattice tui` opens the queue with both sides of the selected pair below it: `s` joins
them, `d` keeps them apart, `k` skips, `u` undoes, `/` filters (`kind=equipment band=high`) and `o` changes the
order. `?` lists every key.

```bash
lattice tui
```

![lattice tui](../assets/cli/fuzer-tui.svg)

What's left needs judgment. Several mentions of the same misspelled thing ("flare drum pmp B") are one thing;
a mention of the crane in one facility's logs is the same crane as in the next entry. Read the records, not just
the names: a mention of "OSB compressor aftercooler B" is about the tag (the position in the process), not the heat
exchanger installed there, so it's **different** from JDE's equipment record with the same description. The
screenshot stops after three answers (`--limit 3`).

!!! tip "Answers settle other pairs"
    After the rule, the rest takes 24 answers (23 same, 1 different), down from about 130 one at a time. Each
    answer can settle other pairs as it goes, so the count falls faster than one per answer (58 at the start, 55
    after two answers above).
    Work in sittings: `--limit 25` stops after 25, and `[q]uit` keeps every answer so far. `--uncertain` puts the
    pairs nearest an even chance first.

### Check the joins

```bash
lattice review --joins
```

![lattice review --joins](../assets/cli/fuzer-joins.svg)

Every join here is right, so each is kept with `k`. Here too, `--limit 3` keeps the screenshot short. With names
muted and Maximo's values mapped, 32 joins are left to check, and what's left is worth a look: a manufacturer
spelled two ways is fine, a serial that differs would not be. Narrow the walk with `--kind` and `--source`.

### Settle the refusal between different things

Pump A's asset and pump B are different, so say so. The refusal is then a decision working, and leaves the issue
list.

```bash
lattice different jde:880226 maximo:A-77133 --why "not the same asset"
```

![lattice different](../assets/cli/fuzer-different.svg)

### Curate

A reliability engineer sets the compressor's criticality and its ISO 14224 class, which no source holds:

```bash
lattice set maximo:LOC/OSB/21/K-2101A criticality=A 'iso14224_class=Compressors / Reciprocating'
```

![lattice set](../assets/cli/fuzer-set.svg)

## 4. Fix at the source, then re-sync

Maximo's serial is corrected, Maximo and the P&ID catch up with the renumbered heater, and the P&ID reader puts
the transmitter under pump B alone.

```bash
lattice sync data/04-fixes
```

![The fixes sync](../assets/cli/fuzer-fixes.svg)

The corrected serial lets Maximo's pump B join SAP's: one merge. The transmitter has one parent again. No issues
left.

![lattice issues after the fixes](../assets/cli/fuzer-issues-after.svg)

The same sync again changes nothing and writes no event:

![The same sync again](../assets/cli/fuzer-resync.svg)

![No events](../assets/cli/fuzer-resync-events.svg)

### Follow the queue from a work system

Every pair that opens or closes in the queue is a change with a sequence number, and a close says why: `joined`,
`kept_apart`, `changed` (one side merged into something else) or `no_longer_suggested`, with the decision or sync
that caused it. A work system follows it the way it follows the id events, and closes its own tasks to match:

```bash
lattice queue --changes --since 228
```

![lattice queue --changes](../assets/cli/fuzer-queue-changes.svg)

`--follow` keeps printing them as they happen, as JSON Lines with `--json`.

### Outside references resolve

Work orders stay in Maximo, time series in PI and the log text in the operator log. Each holds a reference that
Lattice resolves: a PI point by its tag key, a work order by its Maximo asset, a log entry by its mention.

```bash
lattice show tag_key=OSB10PT1001
```

![lattice show tag_key=…](../assets/cli/fuzer-lookup.svg)

A client resolves many at once with `POST /lookup`; all 243 references in the example data name the right thing.

### Where it ended

![lattice show, after review](../assets/cli/fuzer-show-final.svg)

Two log mentions now link to the pump position: one by the accept rule, and one with a typo ("oil exprot pmp A")
that review settled. Neither changed the golden record: `ner` is identity only. The former ids are the mentions' own, kept so a
reference to either still resolves.

```bash
lattice events --entity maximo:LOC/OSB/20/P-2001A
```

![lattice events --entity](../assets/cli/fuzer-history.svg)

The position's whole history: minted on the first sync, each mention minted when its log entry arrived, then
merged into the position, one by the batch of 26 accepted decisions and one by a decision in review.

![lattice status, at the end](../assets/cli/fuzer-final.svg)

141 entities for 141 real things, no suggestions and no issues. In `lattice tui`, `2` opens the physical tree a level
at a time, with the selected thing and where it sits on the right:

![lattice tui, the tree](../assets/cli/fuzer-tui-tree.svg)

## Next

- [Customer 360 guide](customers.md): splits, a job change and an erasure.
- [The ontology](../how-it-works/ontology.md): every identifier rule used here.
