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

### Apply the ontology, with strict off

The plant ontology declares seven kinds, five relation types with the kinds allowed at each end, and identifier
rules: `tag_key`, `serial` and the SAP equipment number match exactly, a description matches when it's 90% alike,
and `fields` say whose value wins (SAP's manufacturer over Maximo's spelling).

```bash
sed -i 's/^strict: true/strict: false/' ontology.yaml
lattice ontology apply ontology.yaml
```

![lattice ontology apply](../assets/cli/fuzer-apply.svg)

### Send the first sync, then resolve once

![The first sync](../assets/cli/fuzer-first-sync.svg)

![lattice resolve](../assets/cli/fuzer-resolve.svg)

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

### Go live, and bring the known decisions

```bash
sed -i 's/^strict: false/strict: true/' ontology.yaml
lattice ontology apply ontology.yaml
```

![Strict on](../assets/cli/fuzer-live.svg)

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

![The second sync](../assets/cli/fuzer-sync.svg)

A heater's SAP functional location was renumbered. SAP sends the record's old key in `previous_keys`, so the
entity keeps its id, and the former tag key as a second `tag_key`, so Maximo, the P&ID and old log entries still
link to it.

```bash
lattice events --since 171 --limit 14
```

![lattice events](../assets/cli/fuzer-events.svg)

The new log entries' mentions are minted. Each is its own entity until it links: by tag key on its own, or by
description through review.

A month later, export pump A fails and the spare is installed in its place, a flare knock-out drum is
decommissioned, and a test location is deleted from Maximo. The guide sends that sync the same way.

### Look at one thing

```bash
lattice find 20-P-2001A
lattice show maximo:LOC/OSB/20/P-2001A
```

![lattice find](../assets/cli/fuzer-find.svg)

Both facilities have a `20-P-2001A`, so `find` returns two tags: Osprey B's and Kestrel's. The tag key starts with
the facility, which keeps them apart.

![lattice show](../assets/cli/fuzer-show.svg)

Osprey B's export pump A position: three records, the values each source gave (Maximo says `OPERATING` where SAP
says `active`), and its relations. `installed_at` is dated: the failed pump's installation closed on the day the
spare's opened.

![lattice neighbors](../assets/cli/fuzer-neighbors.svg)

### Status

![lattice status](../assets/cli/fuzer-status.svg)

200 suggestions: mostly mentions waiting to link by description, and JDE assets, which have no tag key. That's a
real review, not a handful of questions.

## 3. Review

### The suggestions

```bash
lattice suggestions --limit 8
```

![lattice suggestions](../assets/cli/fuzer-suggestions.svg)

### Answer them

```bash
lattice review
```

![lattice review](../assets/cli/fuzer-review.svg)

Read the records, not just the names. A mention of "OSB compressor aftercooler B" in a log is about the tag (the
position in the process), not the heat exchanger installed there, so it's **different** from JDE's equipment record
with the same description. JDE's record and SAP's equipment are the same heat exchanger: **same**. The screenshot
stops after three answers (`--limit 3`).

!!! tip "A big review"
    This one takes about 130 answers. Work in sittings: `--limit 25` stops after 25, and `[q]uit` keeps every
    answer so far. `--uncertain` puts the pairs nearest an even chance first; `--min-score 0.95` only the strong
    ones. Answers settle other pairs as they go, so the count falls faster than one per answer.

### Check the joins

```bash
lattice review --joins
```

![lattice review --joins](../assets/cli/fuzer-joins.svg)

Every join here is right, so each is kept with `k`. Here too, `--limit 3` keeps the screenshot short. Most conflicts in this register are spelling (`OPERATING`
against `active`, criticality `1` against `A`): the sources agree on what the thing is and describe it in their
own words. Narrow the walk with `--kind` and `--source`.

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

Maximo's serial is corrected, and Maximo and the P&ID catch up with the renumbered heater.

![The fixes sync](../assets/cli/fuzer-fixes.svg)

![lattice issues after the fixes](../assets/cli/fuzer-issues-after.svg)

![The same sync again](../assets/cli/fuzer-resync.svg)

![No events](../assets/cli/fuzer-resync-events.svg)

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

Two log mentions now link to the pump position, one of them with a typo ("oil exprot pmp A") that review settled.
The former ids are the mentions' own, kept so a reference to either still resolves.

![lattice status, at the end](../assets/cli/fuzer-final.svg)

141 entities for 141 real things, no suggestions and no issues.

## Next

- [Customer 360 guide](customers.md): splits, a job change and an erasure.
- [The ontology](../how-it-works/ontology.md): every identifier rule used here.
