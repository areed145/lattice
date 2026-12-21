# User guides

Three step-by-step guides, one per use case. Each one takes a namespace from nothing to a clean, settled register
with the `lattice` command line and its [console](../../reference/console.md), through the same three workflows:
[onboarding](../../how-to/onboard-a-source.md), [automated discovery](../../how-to/automated-discovery.md) and
[review](../../how-to/review.md). Every screenshot is a real run of the command above it, or of the console after
the keys the guide names, on the example data in
[`examples/usecases/`](https://github.com/areed145/lattice/tree/HEAD/examples/usecases).

<div class="grid cards" markdown>

-   :material-home-group: **[Homelab](homelab.md)**

    ---

    Devices, servers, sensors and the network in two houses, from seven systems. Learn the loop on a small
    namespace: a refused join, a cloned VM, three name matches.

-   :material-factory: **[Asset register](fuzer.md)**

    ---

    Fuzer's oil and gas register: tags, equipment, wells and drawings from SAP, Maximo, JDE, PI, a P&ID reader and
    mentions found in operator logs. Known decisions, review at scale, outside references.

-   :material-account-group: **[Customer 360](customers.md)**

    ---

    People and companies across a CRM, billing, a help desk, a shop, a newsletter and a data provider. Duplicates,
    subsidiaries, a job change and an erasure.

</div>

## The shape of every guide

```mermaid
flowchart LR
  A[1. Onboard<br/>trial ontology, dry run,<br/>first sync, report, issues] --> B[2. Discover<br/>dry run, sync, events,<br/>show, neighbors, status]
  B --> C[3. Review<br/>accept by rule, review,<br/>joins, refusals, overrides]
  C --> D[4. Fix and re-sync<br/>fixes at the source,<br/>nothing moves]
```

| Step | Commands | What you're looking for |
|---|---|---|
| Onboard | `status`, `ontology apply`, `sync --dry-run`, `sync`, `ontology check`, `issues` | Every kind, relation and identifier declared; issues you can explain. |
| Discover | `sync --dry-run`, `sync`, `events`, `find`, `show`, `neighbors`, `status` | Records join without help; new things get ids, gone things retire; every source synced recently. |
| Review | `accept`, `suggestions`, `review`, `review --joins`, `different`, `set` | Clear matches joined by rule, the rest answered, no wrong joins, curation on top. |
| Fix and re-sync | `sync`, `issues`, `events --entity` | Issues cleared at the source; the same sync twice changes nothing. |

## Before you start

You need Python 3.11 or later and a clone of the repository.

```bash
git clone https://github.com/areed145/lattice && cd lattice
pip install -e .
lattice serve --data-dir /tmp/lattice-guide &      # a Lattice of your own, on port 8095
export LATTICE_URL=http://localhost:8095
```

Each guide then sets `LATTICE_NAMESPACE`, so the commands don't need `-n`, and runs from the use case's directory,
so the paths match the screenshots.

!!! tip "Start over at any time"
    Stop the service and delete its data directory (`/tmp/lattice-guide` above). Every step runs again the same way.

The example data comes in four syncs, as a connector would send it: `01-first`, `02-next-week`, `03-next-month`
and `04-fixes` (the fixes a person made in the source systems after review). Each is a folder with one file per
source, named for the source (`unifi.json`), and each file is that source's full set:

```json
{
  "records": [
    {"key": "lake/5c:aa:fd:82:cc:5f", "kind": "device", "name": "lake/living-room-speaker",
     "identifiers": {"mac": "5c:aa:fd:82:cc:5f", "ip": "10.1.20.139"},
     "attributes": {"network": "IoT", "vendor": "Sonos, Inc."}}
  ],
  "relations": [
    {"type": "connects_to", "from": "unifi:lake/5c:aa:fd:82:cc:5f", "to": "mac=24:5a:4c:ab:01:43"}
  ]
}
```

`lattice sync <folder>` sends every file in the folder as one sync: each source's records and relations replace
what it sent before, and matching runs once at the end. `--dry-run` shows what would change first. A source can
also be a CSV or JSON Lines file of records, with its relations in `<source>.relations.csv`; see
[the command line](../../reference/cli.md#sync-a-folder-of-sources). A real connector sends the same thing to
`POST /api/ns/{ns}/sync` on the [HTTP API](../../reference/api.md) instead.

!!! note "What the guides leave out on purpose"
    Lattice holds what exists, which records are one thing, and how things connect. Readings, work orders, invoices
    and tickets stay in their own systems, which keep a reference that Lattice resolves. See
    [Principle and scope](../../explanation/scope.md).

## Regenerating the screenshots

`python tools/docs_cli.py` follows all three guides against a throwaway Lattice, saves each step's output to
`docs/assets/cli/`, and then runs the use case harness's checks on the result. The interactive review is answered
from each use case's `truth.json`, the way the [harness](../../project/use-cases.md) answers it. Entity ids are
random, so they differ from run to run, and so does the order of pairs with equal scores.
