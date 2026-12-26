# Automated discovery

Once a source is [onboarded](onboard-a-source.md), discovery runs without anyone watching. On a schedule, the connector
sends each source's full set of records. Lattice works out what changed, joins what it can prove, and raises what
it can't for [review](review.md). New things get new ids, things that vanish from every source are retired, and
everything that moved is in the history.

!!! example "Step by step"
    See discovery from the command line in each [user guide](../tutorials/guides/index.md): [homelab](../tutorials/guides/homelab.md#2-discover), [asset register](../tutorials/guides/fuzer.md#2-discover) and [Customer 360](../tutorials/guides/customers.md#2-discover).

```mermaid
sequenceDiagram
  participant S as Source systems
  participant C as Connector (on a timer)
  participant L as Lattice
  participant P as People
  C->>S: read everything
  C->>L: POST /records {source, replace: true, records}
  L-->>C: added, updated, unchanged, removed
  Note over L: exact identifiers join automatically,<br/>similar ones become suggestions
  C->>L: POST /relations {source, replace: true, relations}
  C->>L: GET /events?since=n
  L-->>C: new, merged, split, retired ids
  L-->>P: Suggestions and Issues counts
```

## What a sync does

Each `POST /records` with `replace: true` is the source's whole set. Lattice compares it with the last one:

| In the batch | Lattice |
|---|---|
| A new key | Adds the record. If it shares an `exact` identifier with an entity, it joins it. If not, a new entity is minted. |
| A changed record | Updates it, and resolves again if its identifiers or kind changed. |
| The same record as before | Does nothing. Unchanged records cost nothing, so send everything every time. |
| A key that's missing | Removes the record. An entity left with no records is retired. |
| A key that was missing before | Adds the record. If its entity was retired, that one is back, with the same id and the values set by hand. |

The reply counts each, which is worth logging:

```json
{"added": 2, "updated": 0, "unchanged": 3, "removed": 0, "resolve": {"entities": 15, "changed": 2, "events": 1}}
```

## Example: the next inventory scan

The inventory scanner finds two new items. One carries the same serial number as a pump the ERP and the maintenance
system already know, so it joins that entity on its own, with no decision needed. The other matches nothing, so it
becomes a new entity.

![Chilled water pump 2 after the scan: three records, from the ERP, the maintenance system and the inventory scanner](../assets/screens/discovered-light.png#only-light)
![Chilled water pump 2 after the scan: three records, from the ERP, the maintenance system and the inventory scanner](../assets/screens/discovered-dark.png#only-dark)

The scanner's record carries `SN 40124`, while the maintenance system has `sn40124`. The ontology's `normalize:
[upper, alnum]` makes both `SN40124`, so they match. The entity keeps its id. Its new `scanned` attribute comes from
the scanner, and the record list shows all three sources.

## A connector loop

Lattice doesn't poll anything: the connector owns the schedule. A minimal one, in Python:

```python
import logging, os
from lattice.client import Lattice

lt = Lattice(os.environ["LATTICE_URL"], "assets", token=os.environ["LATTICE_TOKEN"])

def sync():
    for source, read in SOURCES.items():                 # {"erp": read_erp, "cmms": read_cmms, ...}
        try:
            records = read()
        except Exception:
            logging.exception("%s: read failed, skipping this source", source)
            continue                                     # never send an empty set by accident
        logging.info("%s: %s", source, lt.put_records(source, records, replace=True))
    lt.put_relations("cmms", read_cmms_relations(), replace=True)
```

When the sources are export files rather than APIs, the whole loop is one command over the folder they land in:

```bash
lattice sync /exports/          # erp.csv, cmms.json, ... : each source's full set, then one resolve
```

It refuses a source whose file is empty or much smaller than what it has now, so a failed export doesn't remove its
records. Before a connector's first run, or after changing it, `lattice sync /exports/ --dry-run` shows what it
would add, remove, mint and retire, and changes nothing. A client in Python does the same with `lt.sync(...)`, or
`POST /sync`.

Run it from a systemd timer, cron or your scheduler, as often as the sources change. Every 10 to 60 minutes suits
most registers.

!!! danger "A failed read is not an empty source"
    With `replace: true`, an empty batch means "this source has nothing", and every one of its records is removed.
    If a read fails or comes back suspiciously small, skip that source for this run, as the loop above does.

!!! tip "One source per batch"
    Send each source as its own batch, even when one connector reads several. A failure in one then can't remove
    another's records, and the console's Home tab shows which one stopped: each source's last sync, marked **stale**
    after a day.

The reply counts what changed for records and relations alike. A sync that sends the same data again reports
everything `unchanged`, so a log line or an alert can tell a quiet run from a busy one.

## Following the ids

A client that stores Lattice ids (in its own database, a dashboard or a spreadsheet) reads the events after each
sync, and rewrites ids that merged:

```python
seen = load_last_seq()
for ev in lt.events(since=seen):
    if ev["type"] == "merge":
        rewrite_id(ev["id"], ev["into"])          # the old id now points at the winner
    elif ev["type"] == "retire":
        mark_gone(ev["id"])
    seen = ev["seq"]
save_last_seq(seen)
```

A merged id keeps working on every read (it returns the winner with `requested`), so this can run behind. Each
event names the entity's kind and name, the records behind it and its cause (the sync, a decision, an override),
and `?type=` or `?entity=` narrow the list. `lattice events` prints the same in a terminal. The History tab shows
them too:

![The History tab: a merge at the top, then the new entities from the first sync](../assets/screens/history-light.png#only-light)
![The History tab: a merge at the top, then the new entities from the first sync](../assets/screens/history-dark.png#only-dark)

## What still needs a person

Discovery joins only what an `exact` identifier proves. Everything else lands in two places, and their counts on the
tab bar are the signal to look:

- **Suggestions**: likely pairs on weaker evidence.
- **Issues**: joins Lattice refused, and relations that point at nothing.

Both are covered in [Review](review.md). Decisions made there are kept on the records, so the next sync never asks
again.
