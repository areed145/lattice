# Three use cases, tested

Lattice is meant to do one job in any domain. To check that, three use cases with rich example data go through the
same three workflows, [onboarding](../how-to/onboard-a-source.md), [discovery](../how-to/automated-discovery.md) and [review](../how-to/review.md), in one Lattice
instance, with the same harness and nothing domain-specific in it:

| Use case | Namespace | Sources | Records | Things | What it exercises |
|---|---|---|---|---|---|
| [Homelab](#homelab) | `homelab` | 7 | 338 | 253 | Devices, sensors, servers and the network in two houses |
| [Fuzer](#fuzer) | `plant` | 7 | 437 | 141 | Entity matching, NER mentions and linking, the physical graph, maintenance, curation |
| [Customer 360](#customer-360) | `customers` | 6 | 1,108 | 512 | Master data management of people and organizations |

All three pass: after review, every record is in the right entity, every relation links the right things, and every
reference held by an outside system names the right thing. The run uses one Lattice the way the homelab will: an
admin token and one [client token per project](../reference/configuration.md#one-lattice-several-projects).
Nothing leaks between the namespaces (entity ids, records, references), and each project's token is refused on the
others'.

!!! note "Identity and relationships only"
    Lattice holds what exists, which records are one thing, and how things connect. What things do over time stays
    outside: work orders, time series, orders, tickets and log text live in their own systems, which keep a
    reference that Lattice resolves. The examples are built that way, and the run checks those references too.

To run one yourself, step by step with the command line, follow its [user guide](../tutorials/guides/index.md).

## How a run works

Each use case is a directory under
[`examples/usecases/`](https://github.com/areed145/lattice/tree/HEAD/examples/usecases): an ontology, a
`generate.py` that writes the data (the same files every time), four syncs of per-source full sets, the references
outside systems hold, and a `scenario.yaml` with what must hold at the end. The data also comes with its **truth**:
which real thing each record describes. The truth never goes to Lattice. The harness uses it to score each stage,
and to stand in for the reviewer, who knows the things.

```mermaid
flowchart LR
  O[Onboarding<br/>trial sync, strict off,<br/>report, strict on,<br/>known decisions] --> D[Discovery<br/>later syncs,<br/>one source at a time]
  D --> R[Review<br/>suggestions, wrong joins,<br/>refusals, overrides]
  R --> F[Discovery<br/>fixes made at<br/>the source]
  F --> S[Re-sync<br/>nothing may change]
  S --> C[Outside references<br/>and checks]
```

| Stage | What the harness does | What must hold |
|---|---|---|
| Onboarding | Sets the ontology with `strict` off, sends the first sync with one resolve at the end, reads the ontology report, sets `strict` on and imports known decisions. | Nothing undeclared, no relation between kinds the ontology forbids. |
| Discovery | Sends each later sync, one source at a time with `replace`, and follows `/events`. | Exact joins are right (precision stays 1.0 except where the data itself is wrong). |
| Review | Answers every suggestion, splits every wrong join with "Not this thing", decides **Different** on refusals between things that really are different, sets the scenario's overrides. | No suggestions left. |
| Discovery | Sends the syncs after review: the fixes a person makes in the source systems. | Every record in the right entity, every relation right, no issues but expected ones. |
| Re-sync | Sends the last sync again. | Nothing added, updated or removed, no events, no question comes back. |
| Outside references | Resolves every reference outside systems hold with `POST /lookup`. | Each names its thing. |
| Checks | The scenario's expectations: things that must be one, or apart, and where a thing sits in a hierarchy (`place`). | Each holds. |

Scores are pairwise precision and recall of the entities against the truth, and the share of relations that link
the right two things.

```bash
python examples/usecases/harness.py -v                       # all three in one in-process Lattice
python examples/usecases/harness.py fuzer --report run.md    # one, with a Markdown report
python examples/usecases/harness.py --url http://lattice.local:8095 --token $LATTICE_TOKEN --prefix try-
```

`pytest` runs the same thing (`tests/test_usecases.py`, about 20 seconds).

## Results

| Use case | After onboarding | After discovery | After review and fixes | Review | Outside references |
|---|---|---|---|---|---|
| Homelab | precision 1.0, recall 0.96 | precision 0.976 (a cloned VM) | 1.0 and 1.0, relations 1.0 | 2 same, 1 different, 1 split | 158 of 158 |
| Fuzer | precision 1.0, recall 0.82 | recall 0.70 (new mentions wait for review) | 1.0 and 1.0, relations 1.0 | 49 same, about 12 different, 1 refusal settled | 243 of 243 |
| Customer 360 | precision 0.977, recall 0.81 | about the same | 1.0 and 1.0, relations 1.0 | 78 same, 7 different, 7 split | 405 of 405 |

The "different" count for Fuzer moves by a few between runs: entity ids are random, so the order the reviewer meets
the pairs in changes, and one answer can settle another pair. It was about 85 before the plant ontology made
`tag_key` unique, which tells Lattice that two tags with different keys are never one tag.

The harness answers every pair one at a time. The [user guides](../tutorials/guides/index.md) accept the clear matches by
rule first (`lattice accept`), which leaves 25 answers for Fuzer instead of about 60 and about 45 for Customer 360
instead of 92.

## Homelab

Lake and Hewie, as the homelab connector would send them: Home Assistant in each house (devices, areas, floors and
the sensors on each device), Zigbee2MQTT in each house, the UniFi controller, Proxmox, and a hand-kept YAML of the
houses and network gear. Sensor readings stay in InfluxDB and dashboards in Grafana.

| Situation | What Lattice does |
|---|---|
| A Raspberry Pi with two network cards: HA lists both MACs, UniFi sees each as a client | One entity: a record that lists several values of a `unique` scheme bridges them. |
| A server whose serial was typed wrong in the YAML | The join is refused and listed, until the YAML is fixed. |
| A VM cloned with its parent's MAC | Joined wrongly by the MAC; the reviewer splits it off, then the clone gets its own MAC. |
| A printer and a phone HA knows only by name | Suggested by the house-qualified name, answered **Same thing**. The phone's private MAC changes in the next sync. |
| A Sonos and an Echo both called "Kitchen Speaker" | Suggested, answered **Different**. |
| A plug dies and a new one is paired | The old entity is retired, a new one minted. |
| The robot vacuum's integration is re-added | A new HA registry id with `previous_keys`: the entity keeps its id. |
| An access point nobody adopted yet | Its clients' uplinks dangle until it's adopted, then link. |
| A Zigbee child naming a router that left | One dangling relation, expected. |

Golden values: the Zigbee2MQTT manufacturer ("Philips") wins over HA's ("Signify Netherlands B.V."), and both are
listed as a conflict. Paths work across sources: a sensor is part of a device, located in an area, part of a floor,
part of a house.

## Fuzer

An oil and gas asset register at two facilities, from SAP, Maximo, JDE, PI, a P&ID reader, Energy Components and
Fuzer's NER. Fuzer keeps its tag grammar, NER and scorer, and sends canonical tag keys as identifiers. Work orders
stay in Maximo, time series in PI and the log text in the operator log.

| Concern | How the example covers it |
|---|---|
| **Entity matching** | Tags join on Fuzer's tag key across SAP, Maximo, PI and the P&ID; equipment on serial and SAP number; JDE assets by serial, or by facility-qualified description through review. Pump A and pump B, and the same pump at two facilities, are suggested and answered **Different**. |
| **Named entity recognition and linking** | Each mention the NER finds in a log entry is a record with no kind. A tag the grammar can read links by its key; a description, typos included ("oil exprot pmp A"), is suggested and linked in review; a mention of something the register doesn't hold (the crane) stays on its own: a NIL link. The log system keeps a reference to each mention, which resolves to the tag. |
| **Ontology** | Kinds, relation types with allowed ends, identifier rules and field priorities as data, `strict` once onboarding is clean. |
| **Master data** | Golden values by field priority (SAP's manufacturer over Maximo's spelling), conflicts listed, and the copied serial in Maximo refused both ways until it's fixed at the source. |
| **Physical relationships** | Part of (instrument, tag, system, facility), installed at (dated), stored at, flows to (wells to the manifold, along the process), shown on (drawings). Part of is the `physical` hierarchy: the P&ID reader hangs a transmitter on the wrong pump as well as the right one, which is listed as a hierarchy issue until the fixes sync, and the run checks the transmitter's path from the facility down. |
| **Maintenance** | Export pump A fails: its installation closes, the spare's opens on the same day, and the failed pump goes to the warehouse. `GET /relations?at=` answers "what was installed here then". A flare drum is decommissioned with a status and dates, not deleted, so its history still links. |
| **Curation** | Fuzer's must-link and cannot-link pins imported as decisions before go-live, a reviewer's criticality and ISO 14224 class as overrides, a renumbered tag keeping its former key as a second tag key so old logs still link. |

## Customer 360

Customer master data, the most common job for an entity resolution service, across a CRM, billing, a help desk, an
online shop, a newsletter and a company data provider. Orders, invoices and tickets stay in their systems.

| Situation | What Lattice does |
|---|---|
| A company entered twice in the CRM | Joined on the domain (`www.` normalized away). |
| A company the CRM knows by name only | Suggested against billing's legal name ("Inc.", "Ltd" stripped), answered **Same thing**. |
| Northwind Traders and Northwind Trading, two John Smiths | Kept apart: the names are not close enough, or the reviewer answers **Different**. |
| A UK subsidiary entered with its parent's website | Joined wrongly by the domain, split off in review; its tax id and DUNS keep it apart after. The provider's `subsidiary_of` links it to the parent. |
| Two people sharing the `ap@` mailbox in billing | Joined wrongly, split in review; then the connector sends shared mailboxes as a `lookup` scheme. |
| A contact changes her surname | Same email, one entity; the CRM's new name wins, the old one is listed as a conflict. |
| A contact changes jobs | Her old CRM contact closes, a new one opens at the new company; review joins them. `works_at` is dated, so both employers are right at their dates. |
| A consumer asks to be erased | Removed from the shop and the newsletter: the entity is retired. |

## What the runs changed in Lattice

Running real-shaped data found four gaps, now fixed:

- **Several values of a `unique` scheme on one record.** A device with two network cards was refused because its
  two MACs looked like two devices. A record that lists both now proves they belong together.
- **Entities whose records were all removed stayed live.** A `replace` sync that removed a source's last record of a
  thing left the entity in place with no records. It's now retired, with an event.
- **Refusals a decision explains were listed as issues.** Once a person has said two things are different, the
  refusal is the decision working. It's left off the Issues tab (`?decided=true` shows it).
- **Entity pages were slow on a big namespace.** Each one mapped every relation in the namespace again; lookups are
  now cached until the next write, which made the full run three times faster.

## Lessons for connectors

- **Qualify what isn't unique on its own.** Names carry the house (`lake/Living Room Lamp`), HA entity ids too,
  descriptions carry the facility (`OSB oil export pump A`). Lattice compares what it's given.
- **Say how strong each identifier is.** A MAC proves sameness whatever a source calls the thing (`across_kinds`); a
  shared mailbox, a phone or an IP address only finds things (`lookup`).
- **Keep the old key when one changes.** `previous_keys` keeps the record's entity, and sending the former tag key
  as a second identifier keeps old references linking.
- **Don't delete what still has history.** A decommissioned tag stays with a status and dated relations; only things
  that really vanish (a test record) should leave the source's set.
- **Fix at the source.** The serial typed wrong, the cloned MAC and the copied serial were all fixed in their
  systems, and the next sync cleared the issues.

## Limits seen

- Each decision used to resolve the whole namespace again: about 0.1 s at 1,100 records, so the 92 answers in the
  customer review took about 15 s one by one. A decision now resolves only the two entities it names and what's
  joined to them, a few milliseconds. `POST /decisions` with a list (and `lattice accept`) still records them all
  and resolves once.
- Suggestions are computed 200 at a time; a big first review works through them in rounds.
- Field priority applies to every kind alike. The customer register wants the CRM's name for people and the data
  provider's for companies, and uses `legal_name` as a separate field to get it.
- A phone's private MAC changes the UniFi record's key, so the question about it comes back after each change.
