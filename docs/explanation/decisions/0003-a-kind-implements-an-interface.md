# 3. A kind implements an interface on its own terms

Accepted December 2026. Issue: [#129](https://github.com/areed145/lattice/issues/129).

## Context

Helm, Sigint and Conn each need to know what a thing can do: whether it locks, whether it has a tubing pressure. They
can't go by its kind, because kinds are each namespace's own words. In a home every thing from Home Assistant is one
kind, `entity`, whether it's a lock or a thermometer. In a field a well's pressure isn't on the well at all: it's a tag
that is part of the well.

## Decision

- **An interface is declared in the ontology**, with the signals a thing has and the verbs it takes. Lattice ships none.
- **A kind implements it, with a condition where one is needed.** `where` tests the thing's attributes, the way a
  hierarchy's `where` tests a relation's.
- **A kind says where a signal is when it isn't the thing's own**: which relation the thing that gives it has to this
  one, and which attributes pick it out.
- **It's worked out when asked, not stored.** A changed attribute, relation or ontology counts at once, and no event is
  published for it.
- **A missing signal is listed, not refused.** A well with no pressure tag is a gap in the data, not a bad record.

## Not chosen

- **A kind per type of device** (`lock`, `light`). Every source would need to know Lattice's kinds, and two records of
  one thing whose kinds differ don't match.
- **Interfaces named on each record.** Every source would have to send them, and they would drift from the ontology.
- **Values, limits or how to carry out a verb in the interface.** Values are Sigint's, and commands are Helm's.

## Going back

An earlier version refuses an ontology with `interfaces` in it. Take the key out before going back to one.
