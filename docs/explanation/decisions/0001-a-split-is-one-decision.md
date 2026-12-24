# 1. A split keeps one record apart from all the others, as one decision

Accepted December 2026. Issue: [#86](https://github.com/areed145/lattice/issues/86).

## Context

**Not this thing** on the page and `x` in the console recorded one "different" decision, between the record picked and
the first other record of the thing. Records that share an exact identifier join in the order they arrived, so which
one left depended on that order. Picking the first of three records threw out the second, and the first stayed.

Two smaller changes don't work:

- **Let the first side of a "different" decision be the one that leaves.** After splitting off B, then A, from one
  thing, nothing says that A and B differ, so B goes back.
- **Record "different" against every other record, and nothing else.** A record refused by the first one that shares its
  identifier stops there, so the rest fall apart. Splitting the first of three leaves three things.

## Decision

- **A split is "different" between the record and each other record of the thing.** These are ordinary decisions with one
  more value, `split`, which holds the id of the first of them.
- **The rest go on to each other.** A record that a split keeps from joining the one that left tries the others it was
  with. Nothing else changes: a decision that isn't part of a split still stops there, and a record that was split off
  doesn't try the next one.
- **One undo takes all of it back.** Undoing any of its decisions removes them all. History, `lattice console` and the
  page show a split as one row.
- **An undo gives back what the split set aside.** A "same" decision between the record and one of the others can't hold
  with the split, so the split's decision keeps it (`replaced`) and the undo restores it. While a later "different" still
  keeps the two sides apart, that one keeps it instead, until its own undo.
- **"Same" across a split takes it back between the things it joins.** Someone who joins the record with the rest again,
  by any of their records, is saying that it belongs, and nothing is left of the split. When the rest had come apart, the
  split still holds against the part that wasn't named.
- **Only a person joins what a person kept apart.** An automatic join (`scoring.auto_join`) that would bring together the
  two sides of a "different" decision isn't made, and the pair waits in the queue. This holds for every "different"
  decision, not only for splits. Automatic joins made earlier stay.
- **The rest aren't tied together.** Records that only the one split off held together come apart, since nothing else
  says they are one. The answer lists what they are now, and the page and the console say so.

## Data from before, and going back

- **Earlier decisions aren't changed or read differently.** `split` and `replaced` are new, empty columns. With no split
  recorded, every join is tried exactly as before, so an upgrade moves nothing. Earlier splits stay as they were, the
  wrong ones too: undo one and split again.
- **An earlier version opens an upgraded database.** It ignores the two columns, and gives everything decided before the
  upgrade the same groups and ids.
- **Undo the splits made since the upgrade before going back.** An earlier version reads one as separate "different"
  decisions. When the record split off came first, it lets the rest fall apart. It also undoes them one at a time, and
  doesn't give back a "same" that the split set aside. Upgrading again reads them as splits again.

## What it costs

- A thing of 100 records takes 99 decisions to split one off.
- A record that arrives later with the same identifier joins the first record that has it, as before. That can be the
  one that was split off.
- Undoing an earlier split while a later one stands can put its record on either side of the later one.
- An undo brings back the groups and the decisions. An id that merged away because of the split isn't used again.
