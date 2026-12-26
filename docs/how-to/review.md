# Review

Review is where a person settles what discovery couldn't. It comes down to three queues, all in the page and all in
the API: suggestions, issues and conflicts. Every answer is stored so it holds through every later sync.

!!! example "Step by step"
    Each [user guide](../tutorials/guides/index.md) reviews in the [console](../reference/console.md): [homelab](../tutorials/guides/homelab.md#3-review), [asset register](../tutorials/guides/fuzer.md#3-review) and [Customer 360](../tutorials/guides/customers.md#3-review).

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
    The console (`lattice` with no command) has the same queue on its Review tab, with the highlighted pair's two
    sides below the list: `s` same, `d` different, `k` skip, `u` undo, `/` filter and `o` order. See
    [The console](../reference/console.md#review).

### Review at scale

A big first load can raise a hundred questions. Most of them have the same answer for the same reason, so settle
those by rule and keep people for the real choices:

1. **Teach the ontology what's certain.** A scheme a thing has one value of (`unique: true`, such as a tag key or
   a serial) keeps two things with different values out of the suggestions altogether. In the asset register
   guide this alone cut the "different" answers from 82 to 16.
2. **Map each source's words.** `sources.<source>.values` reads `OPERATING` as `active`, so a join isn't listed
   as a disagreement over spelling. `identity_only` keeps mentions' fields out of the golden record, and
   `fields.<field>.conflicts: false` mutes a field expected to differ. See [Sources](../explanation/ontology.md#sources).
3. **Accept the clear matches by rule.** `lattice accept --source ner --kind tag` joins each mention to the one tag
   it matches, and leaves a mention with two equally good tags for a person. `--dry-run` lists them first.
   See [Command line](../reference/cli.md#many-answers-by-rule).

!!! tip "Let a scorer answer the easy ones"
    A client with its own matching logic can post decisions directly (`POST /decisions` with `by` and `why`, or a
    list of them as `{decisions: [...]}` with one resolve at the end), and leave only the close calls for people.
    The `by` field shows later who or what decided.

## The review queue

The open suggestions are a queue: each pair has a score, a confidence band (high at 0.9 and over, medium at 0.7,
low below), a kind, the identifier that suggested it, the sources on each side and when it opened. Lattice keeps it
current as syncs and decisions land, so it can be read a slice at a time. In the console, `/` on the Review tab
takes the filters (`kind=person band=medium`, `source=ner sort=impact`) and `o` changes the order.

`GET /review` takes the same filters (`kind`, `source`, `identifier`, `match`, `band`, `min_score`, `max_score`) and
a `sort`, and pages with `limit` and `offset`. With the page it returns how the whole queue splits by band, kind,
identifier and source, each count taken with the other filters applied, so a screen can show "high 40 · medium 7"
next to its filter.

| Sort | First |
|---|---|
| `score` | the surest pairs, to clear quickly |
| `uncertain` | the pairs nearest an even chance, where a person matters most |
| `impact` | the pairs with the most records and relations at stake |
| `oldest` | the pairs open longest |

### Follow the queue from a work system

Who answers which pair, by when, and who gets reminded are not identity questions, so Lattice leaves them to the
system that runs the work (a ticket queue, a task app, a team's own tool). That system follows the queue's changes:
each pair that opens or closes is one change, with a sequence number, and a close says why.

| Close | Why |
|---|---|
| `joined` | Someone decided they're the same thing. |
| `kept_apart` | Someone decided they're different. |
| `changed` | One side merged into something else, so the pair is now another pair. |
| `no_longer_suggested` | A sync changed the records and the evidence is gone. |

Each change also names its cause: the decision with its `by`, or the sync. Read them with
`GET /review/changes?since=N` (or `lattice events --queue --since N -f`), keep the last sequence number, and open
or close tasks to match. Because a close says who decided, a task answered in the Lattice page or the terminal
closes in the work system too.

## Issues

![The Issues tab: a refused join and a relation end that names no entity](../assets/screens/issues-light.png#only-light)
![The Issues tab: a refused join and a relation end that names no entity](../assets/screens/issues-dark.png#only-dark)

| Issue | What it means | What to do |
|---|---|---|
| **Not joined** | Two records share an `exact` identifier, but a `unique` one disagrees (two serial numbers). | Usually the data is wrong in one source: fix it there, and the next sync clears the issue. If they really are different things (a subsidiary using its parent's website), decide **Different**: the issue is settled, and the shared identifier may not be as strong as the ontology says. |
| **Relation end not found** | A relation points at a record or identifier no entity has, or that more than one has. | Often a timing gap (the other source hasn't synced yet) and it clears itself. If it doesn't, the reference is wrong in the source that wrote the relation. |
| **Hierarchy** | A thing breaks one of a [hierarchy](../explanation/ontology.md#hierarchies)'s rules: two parents where one is allowed, a parent of a kind that can't hold it, no parent where one is required, a cycle, or too many levels. | Usually one source's relation is wrong (a tag hung on the wrong pump): fix it there. If the rule is wrong, change the ontology. |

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
  `PUT /entities/<id>/overrides` for any field, or `e` on the console's Things tab. Overrides win over every source and carry over when the entity
  merges. Clearing one goes back to the sources' value. [Keep it up to date](maintain.md) has the rest of what can be
  changed by hand.

## Wrong joins

When a record has joined an entity it doesn't belong to, open the record on the entity page and choose **Not this
thing: split it off**. That record leaves and is kept apart from each of the others, and one **Undo** takes it back.
The larger side keeps the id. If the same kind of wrong join keeps happening, the identifier behind it should be
`suggest`, not `exact`.

In the console, `c` on the Things tab lists every joined entity whose sources disagree, most disagreements first,
with its records numbered, and `x` splits one off. See [The console](../reference/console.md#things).

!!! note "Review checklist"
    - Suggestions: answer them a slice of the queue at a time, or teach a scorer to.
    - Issues: fix in the source where you can.
    - Conflicts: set a field priority before reaching for an override.
    - Repeated wrong joins: weaken the identifier in the ontology.
