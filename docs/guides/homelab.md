# Homelab guide

Two houses, Lake and Hewie, described by seven systems that each know part of the picture. By the end, every
device, server, sensor and room has one stable id, the network and the rooms connect them, and a sync that changes
nothing changes nothing.

| Source | What it knows |
|---|---|
| `ha_lake`, `ha_hewie` | Home Assistant in each house: devices, areas, floors and the sensors on each device |
| `z2m_lake`, `z2m_hewie` | Zigbee2MQTT in each house: the Zigbee devices and their routers |
| `unifi` | The network controller: every client by MAC, its IP and the access point it's on |
| `proxmox` | The servers and the VMs and containers that run on them |
| `manual` | A hand-kept YAML of the houses, the racks and the network gear |

This is the smallest of the three guides, and the one to start with: every kind of question Lattice asks shows up
once or twice. The [use case write-up](../workflows/use-cases.md#homelab) lists what each situation in the data is
testing.

```bash
cd examples/usecases/homelab
export LATTICE_NAMESPACE=homelab
```

## 1. Onboard

Start by asking Lattice what it knows. The namespace doesn't exist yet, and `status` says so and how to make it.

```bash
lattice status
```

![lattice status, before anything](../assets/cli/homelab-status-new.svg)

### Apply the ontology, with strict off

The [ontology](../how-it-works/ontology.md) says which kinds of thing exist, how they may relate and how each
identifier matches: a MAC or a Zigbee address proves two records are one thing, a name only suggests it, and an IP
address only finds things. For the first sync, turn `strict` off so nothing is refused for being undeclared: you
want to see what the sources really send.

```bash
sed -i 's/^strict: true/strict: false/' ontology.yaml
lattice ontology apply ontology.yaml
```

![lattice ontology apply](../assets/cli/homelab-apply.svg)

### Preview the first sync

`lattice sync` takes a folder with one file per source. Each file is that source's full set: anything the source
sent before and doesn't send now is removed. `--dry-run` works out what the sync would do and changes nothing.

```bash
lattice sync data/01-first --dry-run
```

![lattice sync --dry-run](../assets/cli/homelab-first-dry.svg)

Every record and relation is new, 241 entities would be minted, and one join would be refused. The table lists the
first changes with the records behind each; `--json` lists them all.

### Send it

```bash
lattice sync data/01-first
```

![lattice sync](../assets/cli/homelab-first-sync.svg)

The sync puts every source first and then resolves once, so matching sees everything together. 320 records became
241 entities. Most devices are known to two or three systems (Home Assistant, Zigbee2MQTT and
UniFi), and their MACs and Zigbee addresses joined them without help.

### Read the ontology report

`ontology check` with no file reports on the namespace as it is: how many entities of each kind, how many
relations of each type, which identifiers the records carry, and whether each one is declared.

![lattice ontology check](../assets/cli/homelab-report.svg)

Everything says **yes**. A **not declared** row would be a kind, relation or identifier a source sends that the
ontology doesn't know: add it to the ontology, or fix the connector, before you go on.

### Read the issues

![lattice issues](../assets/cli/homelab-issues.svg)

| Issue | What it means | What to do |
|---|---|---|
| `manual:lake/pve1` and `proxmox:lake/pve1` not joined | They share a MAC, but the serials differ by one character (`Z` against `2`). A serial is `unique`, so Lattice refuses to guess. | The YAML has a typo. Fix it at the source; the next sync joins them. |
| `mac=24:5a:4c:64:75:e9` names no entity | A client is connected to an access point nobody has adopted yet. | Nothing yet: it links once UniFi adopts the access point. |
| `zigbee=0x…` names no entity | A Zigbee device still names a router that has left the network. | Expected. It stays listed until the device re-pairs. |

!!! tip "Issues are for the source, not for Lattice"
    An issue is Lattice declining to guess. Don't work around it with a decision when the data is wrong: fix the
    data where it lives, and the next sync clears it.

### Read the hierarchy

The ontology declares one hierarchy, `location`: a sensor sits in a device, a device in an area, an area on a floor
and a floor at a site, through `part_of` and `located_in`. `lattice hierarchies` checks those rules against what the
sources sent:

```bash
lattice hierarchies
```

![lattice hierarchies](../assets/cli/homelab-hierarchies.svg)

227 things in three trees, four levels deep at most, and no problems. A sensor with no device, or a device in two
rooms, would show here and in `lattice issues`. Rules are checked, not enforced: Lattice keeps what the sources sent
and lists the break.

### Go live: strict on

Put `strict` back and apply again. From now on, a record of an undeclared kind or a relation between kinds the
ontology doesn't allow is refused at the door.

```bash
sed -i 's/^strict: false/strict: true/' ontology.yaml
lattice ontology apply ontology.yaml
```

![Strict on](../assets/cli/homelab-live.svg)

`lattice ontology show` draws what's now in force, with what the data uses next to each part, and
`lattice ontology graph` draws the schema: the location hierarchy from the top down, then every kind with the
relations leaving it.

![lattice ontology show](../assets/cli/homelab-ontology.svg)

![lattice ontology graph](../assets/cli/homelab-schema.svg)

## 2. Discover

### The next sync

A week later the sources send their full sets again. Preview it first:

```bash
lattice sync data/02-next-week --dry-run
```

![lattice sync --dry-run, a week later](../assets/cli/homelab-sync-dry.svg)

Each source's line counts what changed: `+` added, `~` updated, `-` removed, and how many records and relations
are unchanged. The change table says which entities would retire and which would be minted, by name. The garage
plug died and was replaced, so its device and both sensors retire and the new plug is minted. The phone's private
MAC changed, so UniFi's old record leaves.

!!! tip "A sync that would shrink a source is refused"
    If a source's file has far fewer records than the source has now, a broken export is more likely than a mass
    removal. The dry run warns, and the real sync refuses that source unless you pass `--force` (or lower
    `--min-ratio`). Nobody watches a scheduled sync, so this is the guard that matters.

Then send it. In real life this runs on a schedule.

```bash
lattice sync data/02-next-week
```

![lattice sync, a week later](../assets/cli/homelab-sync.svg)

### What happened, as events

Every new id, join, split and retirement is an event. Downstream systems follow them with `lattice events -f` or
`GET /events`, so a reference they hold never goes stale.

```bash
lattice events --since 241 --limit 14
```

![lattice events](../assets/cli/homelab-events.svg)

Each event names the entity and its kind, says what caused it (`← sync of 7 sources`) and lists the records it
covers. A retired id keeps the name it had, so you can tell what left without looking it up. Run `lattice events`
with no `--since` to see the whole history, `--type merge,split` to see only joins and splits, and `--entity` to
follow one thing (see [the end of this guide](#where-it-ended)).

### Look at one thing

The Raspberry Pi in the Lake utility room has two network cards. Home Assistant lists both MACs on one device;
UniFi sees two clients.

```bash
lattice find octopi
lattice show ha_lake:cd678b447a320adc67d5cf47a05b0512
```

![lattice find](../assets/cli/homelab-find.svg)

![lattice show](../assets/cli/homelab-show.svg)

One entity, three records. Home Assistant's record lists both MACs, so it proves the two UniFi clients are the same
device. The ● in `find` means the sources disagree on a value (here, how the name is written). When they
disagree on an attribute, `show` lists each source's value next to the one that won.

`show` and `neighbors` take any reference: an entity id, `source:key`, or `scheme=value` such as
`mac=dc:a6:32:3a:f7:5a`.

![lattice neighbors](../assets/cli/homelab-neighbors.svg)

`neighbors` draws a tree: each relation type and direction, then the things at the end of it.

### Where it sits

`lattice path` gives a thing's place in the hierarchy, from the site down. The living room lamp's power sensor:

```bash
lattice path ha_lake:6f6b026f85023331e39de70f1dab30f9
```

![lattice path](../assets/cli/homelab-path.svg)

`lattice tree` goes the other way: what sits under a thing, a few levels down, with the rest counted.

```bash
lattice tree ha_lake:floor/main --depth 2 --limit 6
```

![lattice tree](../assets/cli/homelab-tree.svg)

### Status

![lattice status](../assets/cli/homelab-status.svg)

With one namespace, `status` also lists its sources: how many records and relations each holds, when it last
synced, and what that sync changed. A source that hasn't synced in a day is marked stale (`--stale HOURS` sets the
limit), which is how you notice a connector that stopped. Three suggestions and three issues wait for a person.
That's the cue for review.

## 3. Review

### The review queue

A name only suggests a match, so pairs that share one wait for an answer in the review queue.

```bash
lattice queue
```

![lattice queue](../assets/cli/homelab-queue.svg)

The queue lists every open suggestion, surest first, with how it splits by confidence band, kind, identifier and
source. `--kind`, `--source`, `--band` and `--sort` narrow and order it when there are more than a few.

### Answer them

`lattice review` shows each pair side by side with the evidence, and records your answer as a decision. A decision
survives every later sync. After a join, it offers to pick the value that wins for each field the two sides
disagree on; Enter keeps the one the ontology's priorities chose.

```bash
lattice review
```

![lattice review](../assets/cli/homelab-review.svg)

The phone and the printer are the same things seen by Home Assistant and UniFi. The two "Kitchen Speaker"s are
not: one is a Sonos, the other an Echo. `[u]ndo` takes back the last answer, and at the end you get one more
chance before leaving. Every answer is stored with your user name (`--by` sets another) and `--why`, if you give
one.

Or work it full-screen. `lattice tui` opens the queue with both sides of the selected pair below it: `s` joins
them, `d` keeps them apart, `k` skips, `u` undoes, `/` filters and `o` changes the order. `?` lists every key.

```bash
lattice tui
```

![lattice tui](../assets/cli/homelab-tui.svg)

Each answer closes its pair in the queue, and the close says why. A work system that tracks review tasks follows
these changes rather than polling, and closes its own tasks to match; who answers, and by when, is its business,
not Lattice's.

```bash
lattice queue --changes --since 5
```

![lattice queue --changes](../assets/cli/homelab-queue-changes.svg)

### Check the joins

Exact identifiers join things without asking. `review --joins` walks joined entities where the sources disagree,
most conflicts first, so a wrong join stands out.

```bash
lattice review --joins
```

![lattice review --joins](../assets/cli/homelab-joins.svg)

`hewie/pihole` holds a container that was cloned with its parent's MAC. `x 3` splits that record off: Lattice records a
**different** decision, and the clone gets an id of its own. The access points are right, so `k` keeps them. The screenshot stops after three (`--limit 3`); the rest are
kept the same way.

!!! tip "Most conflicts are harmless"
    Two sources spelling a name differently is a conflict too. Use `--kind`, `--source` or `--limit` to keep a
    joins review short, `lattice set` to settle a value for good, and `conflicts: false` on a field in the
    ontology to stop counting it as a conflict at all. The [asset register guide](fuzer.md#the-ontology) does
    that for names.

### Curate

Some things no source says. `lattice set` stores a value on the entity itself, over every source, and keeps it
through every sync.

```bash
lattice set manual:lake/pve2 'name=lake/pve2 (media)' role=media
```

![lattice set](../assets/cli/homelab-set.svg)

`--clear role` gives the field back to the sources.

## 4. Fix at the source, then re-sync

After review, the owners fix what Lattice pointed at: the serial typo in the YAML, the clone's MAC, and the access
point gets adopted.

```bash
lattice sync data/04-fixes
```

![The fixes sync](../assets/cli/homelab-fixes.svg)

The serial fix updates one `manual` record, and the two server records merge.

![lattice issues after the fixes](../assets/cli/homelab-issues-after.svg)

The refused join and the unadopted access point are gone. One issue stays: the Zigbee device whose router left,
which is right.

### The same sync again changes nothing

This is the test of a stable register. Send the last sync again:

![The same sync again](../assets/cli/homelab-resync.svg)

![No events](../assets/cli/homelab-resync-events.svg)

Every source says `no change`, so Lattice doesn't even resolve. No event was written and no question came back.
Your decisions held.

### Where it ended

![lattice show, after review](../assets/cli/homelab-show-final.svg)

```bash
lattice events --entity ha_lake:cd678b447a320adc67d5cf47a05b0512
```

![lattice events --entity](../assets/cli/homelab-history.svg)

`--entity` takes any reference and lists that thing's history, including the ids that merged into it. The OctoPi
was minted on the first sync and has been stable since.

![lattice status, at the end](../assets/cli/homelab-final.svg)

253 entities for 253 real things, every relation linked, no suggestions, and one issue you can explain. In
`lattice tui`, `2` opens the location tree a level at a time, with the selected thing and where it sits on the
right. The phone sits at the top: no source places it in a room, and the ontology doesn't require a device to have
a parent.

![lattice tui, the tree](../assets/cli/homelab-tui-tree.svg)

 From here,
a scheduled connector keeps it current, and the [review](../workflows/review.md) loop runs when the Suggestions or
Issues counts go up.

## Next

- [Asset register guide](fuzer.md): the same loop at scale, with known decisions and outside references.
- [Command line](../getting-started/cli.md): every command and option.
