# Review

Review is where a person settles what discovery couldn't. It comes down to three queues, all in the page and all in
the API: suggestions, issues and conflicts. Every answer is stored so it holds through every later sync.

!!! example "Step by step"
    Each [user guide](../guides/index.md) reviews with `lattice review` in the terminal: [homelab](../guides/homelab.md#3-review), [asset register](../guides/fuzer.md#3-review) and [Customer 360](../guides/customers.md#3-review).

## Suggestions

![Two suggestions, each with a score, its evidence, and Same thing and Different buttons](../assets/screens/suggestions-light.png#only-light)
![Two suggestions, each with a score, its evidence, and Same thing and Different buttons](../assets/screens/suggestions-dark.png#only-dark)

Each card is a pair that may be one thing, with a score and the evidence: a shared `suggest` value, or `similar`
values and how close they are.

1. Open either side (the names are links) if the evidence isn't enough on its own.
2. **Same thing** joins them. The smaller entity's id merges into the larger one's.
3. **Different** keeps them apart for good. It covers the whole entities, so another source's copy of either side
   won't raise the same question again.

![After one decision: one suggestion left, and the decision listed with Undo](../assets/screens/decided-light.png#only-light)
![After one decision: one suggestion left, and the decision listed with Undo](../assets/screens/decided-dark.png#only-dark)

Every decision is listed under the suggestions, newest first, with **Undo**.

!!! tip "Review from a terminal"
    `lattice review` shows the same pairs one at a time, side by side, and takes `s`, `d`, `k` (skip), `u` (undo)
    or `q`. After a join, it asks which value wins where the two sides disagree.
    See [Command line](../getting-started/cli.md#review-matches).

### Review at scale

A big first load can raise a hundred questions. Most of them have the same answer for the same reason, so settle
those by rule and keep people for the real choices:

1. **Teach the ontology what's certain.** A scheme a thing has one value of (`unique: true`, such as a tag key or
   a serial) keeps two things with different values out of the suggestions altogether. In the asset register
   guide this alone cut the "different" answers from 82 to 16.
2. **Map each source's words.** `sources.<source>.values` reads `OPERATING` as `active`, so a join isn't listed
   as a disagreement over spelling. `identity_only` keeps mentions' fields out of the golden record, and
   `fields.<field>.conflicts: false` mutes a field expected to differ. See [Sources](../how-it-works/ontology.md#sources).
3. **Accept the clear matches by rule.** `lattice accept --source ner --kind tag` joins each mention to the one tag
   it matches, and leaves a mention with two equally good tags for a person. `--dry-run` lists them first.
   See [Command line](../getting-started/cli.md#many-answers-by-rule).

!!! tip "Let a scorer answer the easy ones"
    A client with its own matching logic can post decisions directly (`POST /decisions` with `by` and `why`, or a
    list of them as `{decisions: [...]}` with one resolve at the end), and leave only the close calls for people.
    The `by` field shows later who or what decided.

## Issues

![The Issues tab: a refused join and a relation end that names no entity](../assets/screens/issues-light.png#only-light)
![The Issues tab: a refused join and a relation end that names no entity](../assets/screens/issues-dark.png#only-dark)

| Issue | What it means | What to do |
|---|---|---|
| **Not joined** | Two records share an `exact` identifier, but a `unique` one disagrees (two serial numbers). | Usually the data is wrong in one source: fix it there, and the next sync clears the issue. If they really are different things (a subsidiary using its parent's website), decide **Different**: the issue is settled, and the shared identifier may not be as strong as the ontology says. |
| **Relation end not found** | A relation points at a record or identifier no entity has, or that more than one has. | Often a timing gap (the other source hasn't synced yet) and it clears itself. If it doesn't, the reference is wrong in the source that wrote the relation. |

!!! note "Fix at the source"
    Lattice keeps records as their sources send them. A correction made in the source system survives every sync,
    while a workaround in Lattice can hide the next mistake from the same place.

A refusal that a "different" decision explains isn't listed: the decision is doing its job, and it's on the
decisions list. `GET /issues?decided=true` shows those too.

## Conflicts and overrides

An amber dot on the Entities tab means sources disagree on a value. The entity page lists each source's value under
the winner.

![An entity page with a manufacturer conflict between the ERP and the maintenance system](../assets/screens/entity-light.png#only-light)
![An entity page with a manufacturer conflict between the ERP and the maintenance system](../assets/screens/entity-dark.png#only-dark)

- If one source is reliably better for a field, say so in the ontology's `fields` priority. That fixes every
  entity at once.
- If one entity needs a value no source has, set it on the entity: **Set name** in the page, or
  `PUT /entities/<id>/overrides` for any field. Overrides win over every source and carry over when the entity
  merges. Clearing one goes back to the sources' value.

## Wrong joins

When a record has joined an entity it doesn't belong to, open the record on the entity page and choose **Not this
thing: split it off**. That records a "different" decision between it and the rest, and the entity splits. The
larger side keeps the id. If the same kind of wrong join keeps happening, the identifier behind it should be
`suggest`, not `exact`.

From a terminal, `lattice review --joins` walks through every entity whose sources disagree and splits off the
records you mark, and `lattice split <entity> <source:key>` splits one. See
[Command line](../getting-started/cli.md#wrong-joins).

!!! note "Review checklist"
    - Suggestions: answer them, or teach a scorer to.
    - Issues: fix in the source where you can.
    - Conflicts: set a field priority before reaching for an override.
    - Repeated wrong joins: weaken the identifier in the ontology.
