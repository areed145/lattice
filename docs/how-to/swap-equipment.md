# Swap a machine and keep both histories

A pump fails and another takes its place. The place in the process, P-101, is the same as before: its alarms, readings and
commands go on. The two pumps are not: what was done to the old one goes with it to the workshop. This works when the place
and the machine are two things in Lattice, joined by a relation with dates.

## 1. Start from the example

[`examples/industrial/ontology.yaml`](https://github.com/areed145/lattice/blob/HEAD/examples/industrial/ontology.yaml) has
ISA-95's levels (enterprise, site, area, unit), positions in the process, and equipment as ISO 14224 divides it (subunits
and maintainable items). Take out what you don't have, then:

```bash
lattice ontology check ontology.yaml
lattice ontology apply ontology.yaml -n plant
```

| Kind | What it is | Known by | Points here |
|---|---|---|---|
| `position` | A place in the process, such as P-101 | Its tag on the drawing | Alarms, commands, readings |
| `equipment` | A machine | Its serial and asset numbers | Work done on it, and what was learned from it |

Never put a machine's serial number on the position's record. The position would then change into another thing at the swap.

## 2. Send what is installed now

```json
{"source": "cmms", "replace": true, "relations": [
  {"type": "installed_at", "from": "serial=SN1", "to": "position=P-101", "valid_from": "2025-01-01"}]}
```

## 3. After the swap, send it again

```json
{"source": "cmms", "replace": true, "relations": [
  {"type": "installed_at", "from": "serial=SN2", "to": "position=P-101", "valid_from": "2026-03-01"}]}
```

`installed_at` has [`history: true`](../explanation/ontology.md#history), so the first pump's installation ends on March 1
and stays. The answer has `"added": 1, "ended": 1`. If the source sends no dates, both are the day of the load, so load daily.

Keep sending the old machine's record, to its store or as scrapped. If its record goes, Lattice retires it, and the
place's history names only the reference its source used.

## 4. Ask what was where

| Question | Call |
|---|---|
| Which machine is at P-101, and which were? | `GET /api/ns/plant/relations?type=installed_at&entity=<P-101's id>` |
| Which was there on May 1? | The same, with `&at=2025-05-01` |
| Where has this machine been? | The same, with `entity=<the machine's id>` |

If a date is wrong, correct it by hand: [change a relation](../reference/console.md#changing-a-thing) in the console, or
make an [edit](../reference/api.md#edits). The correction stays with that installation, also after the machine is swapped.
