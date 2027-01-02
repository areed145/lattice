# The console

`lattice` with no command opens the console: a keyboard-driven, full-screen view of a running Lattice, with
everything a person does by hand in one place. It opens on the banner (any key skips it, `--no-splash` leaves it
out), then on six tabs. The number keys switch between them.

```bash
lattice                                  # on $LATTICE_URL, else http://localhost:8095
lattice -n plant --by alice              # one namespace, deciding as alice
```

The console talks to Lattice over its [HTTP API](api.md), so it runs against your laptop or a server,
in any terminal and over SSH. Every call runs in the background, so the screen never waits on a resolve. It writes
only what a person decides: decisions, [edits by hand](#changing-a-thing), records split off, and undoing them. Sources,
ontologies and syncs come from the [scripting commands](cli.md#scripting-commands) or the API.

## In the browser

`lattice serve` serves this same console at `/`, on its own port, so `http://<host>:8095` opens it on a computer or a
phone with nothing to install. [The page](screens.md) is at `/web`.

- **Signing in.** With an admin token set, a browser is asked for it once and remembers it for 30 days, in a cookie
  that opens the console and nothing else. The console then reads and writes with the admin token. With
  `console.sign_in: false` it opens without asking, and anyone who can reach the port can decide there.
- **A link to a tab** is the address with its name, such as `http://<host>:8095/#review`.
- **On a phone,** tap a tab, a row or a key, swipe to scroll, and use the row of keys below the screen. The lists show
  fewer columns; the rest is in the detail below them.
- **Who decided** is recorded as `console`, since every browser signs in with the same token. Run `lattice --by alice`
  in a terminal to put a name on a decision.
- With only client tokens and no admin token, the console has no token, so it sees and changes only what anyone may.

Each open page is one process on the server, at most `console.limit` of them. The settings are in
[Configuration](configuration.md#keys).

![The console's Review tab in a phone's browser](../assets/screens/console-phone.png){ width="320" }

## Keys

The line at the top of a tab shows what can be chosen there: the key, what it does and what is chosen now, such as `v` Show as
List · **Map**. A click or a tap on a choice does the same as its key.
On Things and Tree it also has what [changes](#changing-a-thing) the selected thing, and `u` once there is a change to undo.

| Key | Anywhere |
|---|---|
| `1` to `6` | Home, Things, Tree, Review, Ontology, History |
| `[` `]` | The tab before, the tab after |
| `↑` `↓` `PgUp` `PgDn` | Move in the list |
| `enter` | Jump to the detail pane (`tab` or `esc` to come back) |
| `g` | Go to any thing: an id, `source:key` or `scheme=value` |
| `e` `x` `j` `a` | [Change](#changing-a-thing), split, join or keep apart the selected thing (see [Things](#things)) |
| `n` | What the selected thing connects to, its [neighbors](#neighbors); `esc` goes back |
| `v` | A drawing in place of the list, and back: a [map](#tree) of the hierarchy on Tree, [one thing](#neighbors) and what it connects to on Things, and the grid of [what connects to what](#ontology) on Ontology |
| `N` | The list of namespaces: enter or a tap shows that one on every tab. A click or a tap on the namespace's name, at the top or the bottom left, opens it too. |
| `B` | The web page, as **Web page** at the top right does. The web page has **Terminal** for the way back |
| `r` | Refresh now (Home, the issues and History also refresh every `--refresh` seconds) |
| `0` | Go to another piece of Ops OS, once `OPS_OS_LINKS` [says where they are](https://areed145.github.io/relay/reference/console/#going-to-another-piece) |
| `?` / `q` | Every key / quit |

## Home

What **needs a look** comes first: sources that haven't synced for a day, issues, and suggestions to settle. A click or tap on
one in the open namespace opens it.

Below is the service at a glance: its version and address, whether writes need a token, each namespace's entities,
records, relations, suggestions and issues, then each source of the open namespace with its records and relations,
when it last synced and what that sync changed. A source that hasn't synced for a day is marked **stale**, the sign
of a connector that stopped. The latest events follow.

![The console's Home tab: what needs a look, the namespace's counts and its sources](../assets/cli/console-home.svg)

## Things

Every entity, with its kind, sources, record count and the fields its sources disagree on. The highlighted one is
shown below: its values (an amber dot marks a value the sources disagree on, with each source's value after it),
its records and its relations, and where it sits in each hierarchy.

| Key | Does |
|---|---|
| `/` | Search: words in the name, `kind=equipment`, `source=erp`. |
| `n` | What the highlighted thing is connected to: its [neighbors](#neighbors). |
| `v` | The same as a drawing. |
| `c` | Only joins whose sources disagree, most disagreements first (and back). |
| `space` `m` | Mark the highlighted thing, or everything the search found (and unmark), to [change them together](#many-at-once). |
| `+` | Add a thing no source knows. |
| `w` | What was retired by hand, and which sources still send it. |
| `u` | Take back the last change you made by hand in this session. |

These act on the selected thing: the one the open tab shows, such as the highlighted entity here. On a tab that shows
nothing of its own, such as Home, History or an empty list, it is the last thing shown. The dialog says which thing it is
for.

| Key | Does |
|---|---|
| `e` | [Change it](#changing-a-thing): its values, its relations, or retire it. With things marked, change them all. |
| `x` | Split a record off: its number in the Records list the open tab shows, or `source:key`. |
| `j` | Join it with another thing, by reference: a decision that they're one. |
| `a` | Keep it apart from another thing, for good: a refused join between things that really are different, say. |

`c` is how to check the joins that exact identifiers made without asking. Each entity of more than one record shows
its records numbered, with the values they disagree on:

![The console's Things tab with c: joins whose sources disagree, a pump's records numbered](../assets/cli/console-joins.svg)

A split keeps that record apart from every other record of the entity, the same as **Not this thing** on the page, so it
holds through every later sync. If only that record held the others together, they come apart too, and the console says
so. 

!!! tip "Most conflicts are harmless"
    Two sources spelling a name differently is a conflict too. Use `/` to narrow the list, `e` to settle a value
    for good, and `conflicts: false` on a field in the ontology to stop counting it as a conflict at all.

### Changing a thing

`e` opens the selected thing: each value with the source it comes from and what the other sources say, then its
relations, then what was taken away from it. `enter` or a tap on a line changes it.
The keys are in a line at the top, to press or to tap. A gray one has nothing to act on in the highlighted line.

![A thing opened with e: its values with their sources, and its relations](../assets/cli/maintain-thing.svg)

| Key | Does |
|---|---|
| `enter` | Change the highlighted line. A value offers what the sources say and what other things of its kind have, or takes what you type. A relation takes a start or end date and details. A line that was taken away is put back. |
| `+` | Relate it to another thing: the relation, from the types the ontology allows for its kind, then the thing, found as you type. |
| `m` | Move the highlighted relation to another thing. |
| `d` | Take the highlighted relation away, or give a value set by hand back to the sources. |
| `t` | Retire the thing and its parts, after a look at everything that goes with it. |
| `u` | Take back your last change. |
| `esc` | Back. |

When a thing already has a place in a hierarchy that allows one, the console asks what became of the old one: it
**moved today** (the old relation gets an end date, so history keeps it), the old one **was never so** (it is taken away),
or **keep both**.

A value set by hand wins over every source, holds through every load and carries over when the entity merges. Numbers,
`true`/`false` and JSON lists are kept as such. [Keep it up to date](../how-to/maintain.md) goes through each job, with the
same as commands. On a phone, tap a line, or a key at the top:

![A thing opened on a phone](../assets/cli/maintain-phone.svg){ width="320" }

### Many at once

Search, mark with `space` or all found with `m`, and press `e`: set one value on all of them, relate or move all of them to
one thing, or retire them. The console shows what would change first, and one `u` takes all of it back. Marks stay through
other searches, so a set of up to 10,000 can be gathered from several; `esc` in that list leaves them, and **Clear the marks**
drops them.

### Neighbors

`n` on any tab shows the things around the selected one, grouped by relation type and direction, in place of the Things
list. `g` does the same for any thing by reference. `→` opens the next hop, and `esc` goes back to where you were.

`v` draws it: the thing in the middle, what points at it on the left and what it points at on the right, each line
named after its relation. The arrow keys or a click pick one of them, `enter` goes on to it, and `v` goes back to the
list. Below 70 columns, as on a phone, it is an indented list. A link from a thing to itself is only in the list.

![The neighbors of a thing, drawn: a server with its guests on the left, and its switch and house on the right](../assets/cli/homelab-tui-around.svg)

## Tree

When the ontology declares a [hierarchy](../explanation/ontology.md#hierarchies), the Tree tab walks it from the
tops: `→` or `enter` opens a level, `←` closes it, and `h` switches hierarchy. On the right, the selected thing and
its path from the top. A thing with two parents shows two paths. The tree reads stored, indexed relation ends, so it
answers in milliseconds on a million records.

`v` draws the hierarchy as a map, from the highlighted thing, and `v` again goes back to the list:

![The console's Tree tab as a map: a server selected on a home network, the way up to the modem in cyan and its guests in amber](../assets/cli/homelab-tui-map.svg)

| Key | On the map |
|---|---|
| `↑` `↓` | The next thing up or down, in the same column. |
| `←` `→` | What the selected thing is under, and the first thing under it (`enter` does the same). |
| `h` | The next hierarchy, on the same thing when it's in that one too. |
| `t` | The next top, when the hierarchy has several. |

A click or a tap picks a thing too. Everything the selected thing is under is cyan and everything under it is amber,
and the lines below the map say both in words. In a network hierarchy, that is a thing's way out and what depends on
it. The last line counts the things of each kind that have no place in the hierarchy, such as devices that name no
connection.

A big hierarchy opens from the top down while there is room: `▸ 37` is a thing with 37 more under it, not drawn, and
picking it opens it. `↻` marks a thing under a second parent, drawn in full where it comes first. Below 70 columns, as
on a phone, the map is an indented list.

## Review

The [review queue](../how-to/review.md#the-review-queue): every open suggestion, surest first, with how it
splits by confidence band, kind and source. Below the list, the highlighted pair's two sides are side by side, with
the identifiers that are the evidence in green and differing values in amber.

![The console's Review tab: two boilers side by side, their shared description highlighted](../assets/cli/console-queue.svg)

| Key | Answer |
|---|---|
| `s` | Same thing: they join. |
| `d` | Different: they stay apart for good. |
| `k` | Skip, for this session. |
| `u` | Undo your last answer. |
| `/` | Filter: `kind=person band=medium source=crm id=email min=0.8 sort=impact` (a bare word is a kind). |
| `i` | The [issues](#issues), and the suggestions again. |
| `o` | Change the order: `score` (surest first), `uncertain` (nearest an even chance), `impact` (most records and relations at stake) or `oldest`. |

Each answer is a decision, stored with your name (`--by`) and the reason `lattice console`. With
[probabilistic scoring](../explanation/ontology.md#scoring), each pair shows its match probability and the weight
of each piece of evidence, and `o` to `uncertain` puts the hard cases first.

When two things you join disagree on a value (a name, a manufacturer), the joined entity keeps the value the
ontology's source priorities chose. To settle it for good, press `e` on it on the Things tab and pick the value.

On a big first load, many suggestions have the same answer: [`lattice accept`](cli.md#many-answers-by-rule) answers
them by rule, and leaves the rest here.

### Issues

`i` on the Review tab shows what no answer settles: the joins Lattice refused, the relations that point at nothing, and
each hierarchy's size and broken rules, with the things that break them. The lines above the suggestions say how many
there are; on a phone, tap them.

![The console's issues: a refused join and a relation end that names no entity](../assets/cli/console-issues.svg)

Fix them in the source that sent them; the next sync clears them. See
[Review](../how-to/review.md#issues).

## Ontology

The ontology in force, drawn: kinds, [interfaces](../explanation/ontology.md#interfaces), relations, identifiers, hierarchies and sources, with what the data uses next
to each part; the schema as trees (each hierarchy's kinds from the top down, then every kind with the relations
leaving it); and, with probabilistic scoring, what each identifier's agreement is worth. To change it, edit the
YAML (`lattice ontology show`), try it with `lattice ontology check FILE` and apply it with
`lattice ontology apply FILE`.

`v` shows **what connects to what** instead: a grid with every kind down the side and the kinds something points at across the top.
Each cell has the relations that join the two and how many there are. An amber **none** is a relation the ontology allows that
nothing uses. A red one is there though the ontology doesn't allow it, by the relation type's kinds or by the parents a
hierarchy lets a kind have. The arrow keys move over the grid. Below 70 columns, as on a phone, it is a list.

## History

Every decision and every [edit by hand](#changing-a-thing), newest first, with who made it, why and when, and the latest
events below. An edit's number starts with `e`. `z` takes the highlighted one back, after a confirmation that shows what it
did. A split is one row, and `z` takes all of it back. Taking back an automatic join records the pair as different, or the
next resolve would join it again.

![The console's History tab: one decision and the events it caused](../assets/cli/console-history.svg)

Downstream systems follow the same events with [`lattice events -f`](cli.md#follow-the-history) or `GET /events`.
