# 2. Edits sit over what sources say

Accepted December 2026. Issue: [#98](https://github.com/areed145/lattice/issues/98).

## Context

A person could set values on an entity, and nothing else. A relation written or deleted by hand was undone by the next
full load of its source, and so was a record deleted because its thing was gone. There was no list of what people had
changed, and no undo.

## Decision

- **Nothing a source sent is changed or lost.** A corrected relation keeps what its source says beside the correction. A
  retired thing's records are set aside, not deleted. Later loads update both, so an undo gives back what the source
  says now.
- **What people add is a source of its own, `hand`.** Added things and relations go through the same resolve, graph and
  hierarchies as any other, and a source's record can join a thing added by hand.
- **An edit is one transaction with one undo.** Its changes are all made or none is. It is stored as each row before and
  after, and an undo is refused when a row was changed again since, naming the later edit.
- **Retiring is said by a person, and is about records.** Set-aside records stay out of every load by their source and
  key. A new record under another key is a new thing: Lattice doesn't guess that it's the old one.
- **The ontology says what a part is.** `part: true` on a relation type, or the list of kinds that are parts. Lattice doesn't read it from a relation's name
  or from hierarchies, because a room is in a floor's tree and isn't a part to throw away with it.

## Not chosen

- **Write the edit back to the source.** Lattice has no connectors, and many sources can't be written.
- **Let edits compete by priority or date, like sources.** A person's correction would then come and go with the
  ontology or the next load's timestamps.
- **A flag on the entity that hides it.** Its records would go on joining others, and every reader would need to know
  about the flag.

## Data from before, and going back

- **Nothing moves on upgrade.** The tables are new and empty. Values set before stay as they are; they have no edit to
  undo, and are cleared as before. A namespace with a source named `hand` keeps it, but can't load it again.
- **Take back the edits that matter before going back to an earlier version.** An earlier version ignores the new
  tables: the next load brings back retired things and undoes corrections. Added things and relations stay, as records of
  `hand`.
