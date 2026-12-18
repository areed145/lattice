# Onboard a source

Onboarding is how a new system joins a namespace: a new client with its own namespace, or one more source in a
namespace that already has some. The goal is a first sync where every exact join is right, and everything uncertain
is a suggestion rather than a wrong merge.

!!! example "Step by step"
    Each [user guide](../guides/index.md) starts with onboarding from the command line: [homelab](../guides/homelab.md#1-onboard), [asset register](../guides/fuzer.md#1-onboard) and [Customer 360](../guides/customers.md#1-onboard).

```mermaid
flowchart LR
  K[Choose keys<br/>and identifiers] --> O[Write the<br/>ontology]
  O --> T[Trial sync on a<br/>scratch Lattice]
  T --> C{Check<br/>Ontology, Issues,<br/>Suggestions}
  C -->|wrong joins or noise| O
  C -->|looks right| L[First live sync]
  L --> S[Schedule it:<br/>discovery]
```

## 1. Choose keys and identifiers

For each source, decide three things before writing any code.

- **The key.** The source's own stable id for a thing: a registry id, an equipment number, a database primary key.
  Not a name. If keys can change, send the old one in `previous_keys` when they do.
- **The identifiers.** What the source knows that another source also knows: a serial number, an asset tag, a MAC
  address, a tax id, an email. List them per source and note which ones are shared.
- **How strong each identifier is.** A serial number proves two records are one thing. A name, a description or an
  IP address only suggests it.

!!! tip "Write the evidence table first"
    A table of sources against identifiers, with "proves", "suggests" or "lookup only" in each cell, is the
    ontology. It also shows which sources can't be joined to anything yet.

## 2. Write the ontology

Turn that table into the namespace's [ontology](../how-it-works/ontology.md). Keep it in the client's repository,
then `PUT` it at start-up or list it as an `ontology_file` in Lattice's [config](../getting-started/configuration.md).

```yaml
label: Assets
kinds:
  equipment: {label: Equipment}
  location:  {label: Location}
identifiers:
  serial:      {match: exact, normalize: [upper, alnum], unique: true}   # proves, and one per thing
  asset_tag:   {match: exact, normalize: [upper, alnum]}                 # proves
  description: {match: similar, normalize: [lower, collapse], threshold: 0.85}   # suggests
fields:
  manufacturer: {priority: [cmms, erp]}     # the maintenance system has the better value
source_priority: [erp, cmms, inventory]
```

- Use `exact` only for identifiers that prove sameness, and add `unique: true` to the ones a thing can only have
  one of. That turns a wrong join into an [issue](review.md#issues) instead of a merge.
- Use `suggest` or `similar` for names and descriptions, and `lookup` for values that move (an IP address).
- Leave `strict` off for now, so the first sync shows you everything the sources send.

## 3. Trial sync on a scratch Lattice

Run a throwaway Lattice with its own data directory, and sync every source into it once:

```bash
LATTICE_DATA_DIR=/tmp/lattice-trial lattice serve --port 8099
```

```python
from lattice.client import Lattice

lt = Lattice("http://localhost:8099", "assets")
lt.put_ontology(ontology)
for source, records in read_all_sources():          # your connector's code
    lt.put_records(source, records, replace=True, resolve=False)
lt.resolve()                                        # once, after the last source
```

`resolve=False` on each batch and one `resolve()` at the end keeps a big first load fast.

If the sources are exports (CSV, JSON or JSON Lines), the [command line](../getting-started/cli.md) does the same
without code:

```bash
export LATTICE_URL=http://localhost:8095 LATTICE_NAMESPACE=assets
lattice ontology apply ontology.yaml
lattice sync exports/ --dry-run        # erp.csv, cmms.csv, ...: what would join, and how many entities
lattice sync exports/                  # each source's full set, then one resolve
```

The dry run is the cheapest trial there is: it shows how many entities the sources would make and which records
would join, before anything is written.

## 4. Check, and tighten

Open the page and work through three tabs.

**Ontology.** Every kind, relation type and identifier scheme the sources sent, with counts. Anything marked **not
declared** is a typo in the connector or a gap in the ontology.

![The Ontology tab after a trial sync](../assets/screens/ontology-light.png#only-light)
![The Ontology tab after a trial sync](../assets/screens/ontology-dark.png#only-dark)

**Issues.** Refused joins and relations that point at nothing. A few are normal (real data has mistakes). Many of
the same kind mean an identifier is weaker than you thought, or the connector isn't canonicalizing it.

**Suggestions.** Too many means a `similar` threshold is too low. None at all, when you expected some, means it's too
high or the scheme isn't being sent.

Then check a handful of entities you know well, from each source, on the Entities tab. Change the ontology and sync
again until they're right. Setting an ontology resolves the namespace again at once, so you can try thresholds
without resending records.

`lattice ontology check ontology.yaml` tries a changed ontology on a copy of the data and reports the same counts,
without changing the namespace. `lattice suggestions`, `lattice issues` and `lattice show <ref>` show the three
tabs and an entity in a terminal.

!!! warning "Don't start with exact names"
    Two things with the same name are often different things. Start names as `suggest` and promote a scheme to
    `exact` only once the trial shows it never joins the wrong pair.

When it looks right, set `strict: true`. From then on, a record with an undeclared kind or scheme is refused, so a
connector bug fails loudly instead of quietly adding noise.

## 5. Bring decisions with you

If the things were already matched by hand somewhere else (a spreadsheet, the old system's alias list), post those
as [decisions](review.md#suggestions) before going live, so nobody answers the same question twice:

```python
lt.decide("erp:EQ-1003", "inventory:INV-5531", same=True, by="migration", why="old alias list")
```

Or, from a terminal: `lattice same erp:EQ-1003 inventory:INV-5531 --by migration --why "old alias list"`, or a
whole list at once with `lattice decisions import pairs.csv --by migration`.

Decisions are stored against records, so they hold through every later sync.

## 6. Go live

Point the connector at the real Lattice, with a token, and run the first sync. Then put it on a schedule: that's
[automated discovery](discovery.md).

!!! note "Onboarding checklist"
    - Every source has a stable key, and `previous_keys` where keys change.
    - Every shared identifier is declared, with the right `match` and `unique`.
    - The Ontology tab shows nothing undeclared, and `strict: true` is set.
    - Known pairs are imported as decisions.
    - The connector reads `/events?since=` if it stores Lattice ids.
