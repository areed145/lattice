# 4. A load ends what it no longer has, where history is kept

Accepted December 2026. Issue: [#132](https://github.com/areed145/lattice/issues/132).

## Context

A full load is everything a source says now, so what it leaves out is deleted. For most relations that is right. For which
machine is where it loses the history: after a swap, a source that lists only today's installations makes the place forget
the old pump. Few registers send their own history.

## Decision

- **The ontology says which relation types keep their history**, with `history: true`. Without it nothing changes.
- **What a full load leaves out ends, on the day what took its place started**, or on the day of the load. It gets a key of
  its own, so the source can send the same relation again later as a new period.
- **A new one without a start date starts on the day of the load, if it follows another.** The first one known has none:
  Lattice doesn't make up a date for what was there before it looked.
- **Dates from a source or a person win** over the ones Lattice works out.

## Not chosen

- **Keep history for every relation.** A drawing that is corrected would leave wrong lines behind as history.
- **A separate table of past relations.** Every read with `?at=` would have to look in two places.
- **Refuse two machines at one position.** Some positions hold two, and a source can overlap by a day.

## Limits

- When one load misses a relation by mistake and the next has it again, the period goes on if the source sends its start date.
  Without one there are two periods, with a gap between. `min_ratio` looks at records only, so a load that lost its relations
  isn't stopped.
- An earlier version ignores `history`. Its next full load deletes the ended relations.
