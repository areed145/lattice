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

### Send the first sync, then resolve once

Each file is one source's full set. `--replace` says so: anything the source sent before and doesn't send now is
removed. `--no-resolve` holds the matching until the last file is in, so the first resolve sees everything at
once. Relations go with `--force` because some sources have none, and an empty full set is still a full set.

![The first sync](../assets/cli/homelab-first-sync.svg)

![lattice resolve](../assets/cli/homelab-resolve.svg)

320 records became 241 entities. Most devices are known to two or three systems (Home Assistant, Zigbee2MQTT and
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

### Go live: strict on

Put `strict` back and apply again. From now on, a record of an undeclared kind or a relation between kinds the
ontology doesn't allow is refused at the door.

```bash
sed -i 's/^strict: false/strict: true/' ontology.yaml
lattice ontology apply ontology.yaml
```

![Strict on](../assets/cli/homelab-live.svg)

## 2. Discover

### The next sync

A week later the connector sends every source's full set again, this time letting each push resolve. Nobody
watches this step in real life: it runs on a schedule.

![The second sync](../assets/cli/homelab-sync.svg)

Each line says what changed for that source. New devices are `added`, ones that left are `removed`, and the
resolve after each push says how many entities moved.

### What happened, as events

Every new id, join, split and retirement is an event. Downstream systems follow them with `lattice events -f` or
`GET /events`, so a reference they hold never goes stale.

```bash
lattice events --since 241 --limit 14
```

![lattice events](../assets/cli/homelab-events.svg)

New devices are minted, including the plug paired to replace the garage plug that died. The retired ids are
records that left: the dead plug, and the phone's old UniFi record, since its private MAC changed. Run `lattice events` with no `--since` to see the whole history.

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

### Status

![lattice status](../assets/cli/homelab-status.svg)

Three suggestions and three issues wait for a person. That's the cue for review.

## 3. Review

### The suggestions

A name only suggests a match, so pairs that share one wait for an answer.

![lattice suggestions](../assets/cli/homelab-suggestions.svg)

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
    Two sources spelling a vendor differently is a conflict too. Use `--kind`, `--source` or `--limit` to keep a
    joins review short, and `lattice set` to settle a value for good.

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

![The fixes sync](../assets/cli/homelab-fixes.svg)

![lattice issues after the fixes](../assets/cli/homelab-issues-after.svg)

The refused join and the unadopted access point are gone. One issue stays: the Zigbee device whose router left,
which is right.

### The same sync again changes nothing

This is the test of a stable register. Send the last sync again:

![The same sync again](../assets/cli/homelab-resync.svg)

![No events](../assets/cli/homelab-resync-events.svg)

Every record is `unchanged`, no event was written, and no question came back. Your decisions held.

### Where it ended

![lattice show, after review](../assets/cli/homelab-show-final.svg)

![lattice status, at the end](../assets/cli/homelab-final.svg)

253 entities for 253 real things, every relation linked, no suggestions, and one issue you can explain. From here,
a scheduled connector keeps it current, and the [review](../workflows/review.md) loop runs when the Suggestions or
Issues counts go up.

## Next

- [Asset register guide](fuzer.md): the same loop at scale, with known decisions and outside references.
- [Command line](../getting-started/cli.md): every command and option.
