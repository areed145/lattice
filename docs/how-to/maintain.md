# Keep it up to date

Sources bring in most of what Lattice knows. The rest is up to you: a value every source has wrong, a relation nobody
wrote down, a device that is gone. What you change by hand holds over every source and through every load, and each
edit can be taken back.

!!! note "Fix at the source first"
    If the source can be corrected, correct it there: everything else that reads it is right too. Edit in Lattice what
    no source knows, or what its source can't say.

| The job | The command |
|---|---|
| [A value is wrong](#correct-a-value) | `lattice edit set` |
| [A thing is missing](#add-a-thing) | `lattice edit add` |
| [A relation is missing or wrong](#relate-correct-and-move) | `lattice edit relate`, `correct`, `unrelate` |
| [A thing is gone for good](#retire-what-is-gone) | `lattice edit retire` |
| [Hundreds of the same](#many-at-once) | `--file` with any of `set`, `relate` and `retire` |
| [That was a mistake](#take-an-edit-back) | `lattice edit undo` |

Every one takes `--dry-run`, which says what would change and changes nothing, and `--why`, a note kept with the edit.
A thing is named by its id, a record (`scada:W-104`) or an identifier (`serial=SN40123`).

## Correct a value

```bash
lattice edit set scada:W-104 route=R7 --why "moved to the north route"
```

Your value wins from then on, and the thing's page still shows what each source says. `route=null` gives the sources'
value back.

## Add a thing

```bash
lattice edit add pump "Spare transfer pump" status=spare --identifier serial=SN40123
```

Lattice warns when something with that name is there already. Give an identifier if you can: when a source sends a
record with the same one, the two join, and the thing keeps its id and relations.

## Relate, correct and move

```bash
lattice edit relate located_in scada:W-104 pads:P-12
lattice edit correct 118 port=7
lattice edit unrelate 118
```

Only the relation types the [ontology](../explanation/ontology.md) allows between the two kinds are taken. The number is
the relation's id, from `GET /api/ns/<ns>/relations?entity=<id>`.

To move a thing, take away the old relation and add the new one. Lattice warns when a thing has two places in a
hierarchy that allows one. When the old place was true until now, give it an end date instead
(`correct 118 --valid-to 2026-12-26`), so the tree of last month still shows it there.

## Retire what is gone

Say a network beacon is taken down. Its light and its signal sensor are still in the inventory, and the next load would
bring them back if you only deleted the records.

```bash
lattice edit retire "devices:beacon-guest" --dry-run
lattice edit retire "devices:beacon-guest" --why "removed from the network"
```

The dry run lists the parts that go with it, and the relations other things lose. Then:

- **History stays.** The id, its events and its values are kept, and the id is never given to another thing.
- **No load brings it back.** Its records are set aside. A load that still has them says how many it held back.
- **You can see what still sends it.** `lattice edit retired` names the source to tidy up.
- **Other pieces are told.** A `retired` event goes out for each thing.

What counts as a part is the ontology's to say, with [`part: true`](../explanation/ontology.md#parts). `--no-parts`
leaves them.

If the source only stops listing it, there is nothing to do: a full load retires it, and it comes back if the source
lists it again. Retire by hand what a source goes on sending, or what must not come back.

## Many at once

```bash
lattice edit set --file routes.csv --dry-run
lattice edit relate --file moves.csv --why "pad 12 split"
lattice edit retire --file plugged.csv --why "plugged and abandoned 2026"
```

```csv title="routes.csv"
thing,route,operator
scada:W-104,R7,
scada:W-105,R7,dana
```

The file is one edit: made whole, or not at all when a row is wrong, and taken back by one undo. An empty cell leaves
that value alone.

## Take an edit back

```bash
lattice edit list
lattice edit undo 12
```

All of the edit goes back. A retired thing returns with its id and its relations, and with what its sources say now.
If something in it was changed again since, Lattice says which later edit to take back first.
