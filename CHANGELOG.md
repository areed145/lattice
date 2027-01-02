# Changelog

All notable changes to Lattice. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- People can open Lattice's page by their own sign-in (#179): `sign_in` checks the token that the gateway's door passes on, and `roles` says which groups may change something. Reads then need a token or a sign-in.
  Without it nothing changes.
- While reads are open, the log says who reads without a token, once an hour each (#179), so that they can have one before reads are closed.
- Switch between the terminal console and the web page both ways (areed145/relay#895): **Web page** at the top right of the console, or `B`, and **Terminal** on the web page.
- A kind in an ontology can have `sorts` (#176): what its things are called and colored by what their attributes say, such as a gas line and a water line. `GET /api/ns/<ns>/map` has
  the `label` and `color` of each thing. An earlier version can't read an ontology that has them.
- `GET /api/cards?entity=<id>` says where a thing is, what is in it, what it is connected to, and its details with the source of each, as cards that any screen can
  draw (areed145/relay#32). It finds the namespace itself.
- A hierarchy in an ontology can say `contains: false` (#160): what is under a thing there isn't in it, such as what flows to it. `GET /api/ns/<ns>/hierarchies` has it for
  every hierarchy, `true` unless the ontology says otherwise. Ask for it before you read a hierarchy as what a thing is part of.
  It also marks one as `physical`, the one that says what is part of what, so that every piece takes the same one. A call that names no hierarchy gets that one, where an
  ontology with two refused it (#165).
- The lake's deployment can give Dossier a token of its own, `LATTICE_DOSSIER_TOKEN`, that writes only to the namespaces whose documents it reads (areed145/lattice#156).
- Places on the Earth: a thing's `geometry` attribute is a GeoJSON point, line or area in longitude and latitude, or it has a `latitude` and a `longitude`. `GET /api/ns/<ns>/map` serves them as a FeatureCollection, with what is inside what and what depends on what (#150, #152).
- `GET /api/ns/<ns>/match?text=` says which things words written somewhere else could mean, such as a tag on a drawing or a name in a procedure, best first, each with a score and why. It only suggests: a person decides (#153).
- The terminal console shows the keys that change things where they work, on the line of choices, so a tap does the same on a phone:
  change or retire the selected thing on Things and Tree; add a thing, mark things and list the retired on Things; undo once there is
  something to undo; and take an edit back on History. A thing's own screen has a line with all of its keys, with those that don't act
  on the highlighted line in gray. They were in the footer, cut off on a phone, or only on the `?` page (#99).
- The lake's deployment can give the other house a token of its own, `LATTICE_HEWIE_TOKEN`, that writes to the `home` namespace only, so that house can load
  its Home Assistant registry on a schedule without the admin token. Reads stay open, and it no longer starts with every token blank (areed145/relay#213).
- The terminal console's Ontology tab shows what connects to what: a grid of kinds, each cell with the relations that join two of them and
  how many there are, with those the ontology allows but nothing uses in amber, and those it doesn't allow in red. `v` or a tap
  opens it, and on a phone it is a list (#145).
- `history: true` on a relation type keeps what was so before. A full load ends a relation it no longer has, instead of deleting it, and a new one with no start date starts that day when it follows another, so a swapped pump and the place it was in both keep their history. Counts say how many `ended`. [`examples/industrial`](examples/industrial/ontology.yaml) is an ontology to start from, with ISA-95's levels and ISO 14224's equipment, and there is a guide to a swap (#132).
- An ontology can declare interfaces: the signals a thing has and the verbs it takes, whatever its kind. A kind says which it `implements`, for all its things or those whose attributes fit, and which related thing gives a signal. Entities carry `interfaces`, `GET /api/ns/<ns>/entities?interface=` lists by one, an entity's `signals` says which thing gives each, and `GET /api/ns/<ns>/interfaces` says what has each and what is missing. An earlier version can't read an ontology that declares them (#129).
- A kind can say which class it is: `place`, `equipment`, `reading` or `group`, the same words in every namespace, so a client need not know a namespace's kinds. Entities and `kind_info` carry it, and `GET /api/ns/<ns>/entities?class=` lists by it. It is optional, and any other word is refused (#109).
- The terminal console changes things by hand. `e` opens a thing: each value with the source it comes from and what the others say, its relations, and what was taken away. From there you set a value, relate it, move it, take a relation away or retire it, and `u` takes the last change back. On Things, `+` adds a thing, `space` and `m` mark things to change together, and `w` lists what was retired and which sources still send it. History shows edits beside decisions. `e` used to take a line of `field=value` (#99).
- Edits by hand that hold through every load: set values on a thing, add a thing no source knows, relate two things, correct a relation or take it away, and retire a thing that is gone, with its parts. Changes made together are one edit, with who and why, a dry run first and one undo. They are at `/api/ns/<ns>/edits`, in the Python client, and as `lattice edit`, which also takes a CSV file for hundreds at once. An entity's `values` says which source each value comes from and what the others say. A relation type can say `part: true`. The source name `hand` is Lattice's own now: a full load under that name is refused (#98).
- `part` on a relation type also takes the kinds that are parts, such as `part: [entity]`, for a type that also says other things, such as which floor a room is on. A kind set by hand counts at once for the changes after it in the same edit (#112).
- At the lake, Dossier may write to `offshore`, the made-up offshore field's namespace, as it may to those of the other two exercise sites (#172).

### Changed

- The review check on a pull request fails when nothing was reviewed and warns when it was only skimmed, and the drills job runs every drill in Relay's `drill/`
  (areed145/relay#406). It prints how
  the review ended, in the review's own words (areed145/relay#419).
- The files every piece's terminal console shares are Relay's latest: a console can open with a person's own sign-in
  (areed145/relay#368). Nothing here uses it yet.
- The files every piece's terminal console shares are Relay's latest: a console can have the browser keep a line of text
  (areed145/relay#339). Nothing here uses it yet.
- The project pages, the README and the docs home say that events are published on Relay and Sigint reads its assets here (areed145/relay#290).
- The terminal console's Home starts with what needs a look, without the banner: sources that haven't synced for a day, issues and
  suggestions. A click or tap on a line opens it. The status line says how many there are, or why Lattice can't be read. The footer leaves
  out the tabs' numbers and keys with nothing to act on, `[` and `]` go to the tab before and after, and a column with nothing in it isn't
  shown (#94).
- The terminal console reads Home, the issues and the history again every 30 seconds, as `--refresh` says. It never did, so an open
  console showed what was so when it started, until `r` (#94).
- The terminal console has 6 tabs instead of 8: Home, Things, Tree, Review, Ontology and History (#91). `n` on any thing shows its
  neighbors and `esc` goes back, so there is no empty Neighbors tab. Review has the suggestions and says how many issues there
  are, which `i` shows. `--tab` and addresses with the old names open the tab that has their rows now.

### Fixed

- A `where` on a kind's `sorts`, on `implements` and on a signal reads an attribute that carries its unit, as `{value, unit}` (#178). It never fit before, so the lines
  of a site's register all had one color on the map. A sort's `color` has to be text.
- The homelab example's `network` says `contains: false` (#171), so what is connected to a switch no longer counts as a part of it.
- The hierarchies of an ontology keep the order they were written in when Lattice restarts (#169). They came back in the order of the alphabet, so another one could be the
  physical one, and a screen listed them differently. An ontology from before has lost its order: load it once more. A namespace with an `ontology_file` gets it back by itself.
  A thing's card *Where it is* goes by the physical one first.
- On a map, a thing is in what it is part of, by the physical hierarchy and no other. A hierarchy of which gate each pad is behind put the pads in the gate, and Conn then drew only the gate (#161).
- The terminal console shows its choices where they work. A line at the top of each tab has the namespace, the hierarchy, list or
  drawing, and what a thing connects to, each with its key and what is chosen now, and a click or a tap does the same. `v` means list
  or drawing on every tab that has both, wherever the focus is, and draws the selected thing from the list of things too. These keys
  were only in the footer or on the `?` page (#144).
- On a thing's cards, a name kept in the same folder as the thing goes without it (*PAD-1*, not *northfield/PAD-1*), and its shape's
  coordinates are no longer a detail (#166).
- The terminal console shows how to get to another namespace. `N` is on the screen whenever there is another, and opens a list to pick
  from, and so does a click or a tap on the namespace's name at the bottom left, which is the way on a phone. `N` used to go to
  the next one, and only the `?` page said so (#142).
- A write that can't start, because another process holds the database file, no longer leaves Lattice hanging until a restart (#138). The
  write fails as before, and the next one goes ahead. A write that fails as it is saved is rolled back, so later writes work too.
- A request and the thread that publishes to Relay no longer read the store at the same moment (#137). When `relay.namespaces` is empty, a
  request could fail with a 500 or list a namespace with another's entity count, and a publishing pass could stop until the next one.
  The same goes for threads that share a `Store` in Python. A read now takes the lock that requests already take.
- The automatic review of a pull request waits for the agents it starts, and no longer ends with nothing reviewed (areed145/relay#427).
- Undoing a value set by hand works after its thing has merged into another (#125). Lattice listed the edit as taken back, and the value stayed.
- Taking back an edit that retired many things is quick: 4,000 took 4.5 seconds to bring back, and 10,000 so long that the client gave up (#110).
- A part of two things goes when both are retired in one edit, whichever comes first. It used to be left behind. A relation that has ended no longer makes something a part, or keeps a part from going (#116).
- Moving a thing in one edit, with an end date on the old relation, no longer warns that it has two places (#99).
- Listing what was retired by hand is quick after a big edit too: with 2,000 things retired in one, it took 12 seconds and a gigabyte (#99).
- A thing that a source leaves out of one load, and has again in a later one, comes back with its id and the values set by hand. It used to
  come back as a new thing. The event is a mint with `returned: true`. Lattice remembers this from the upgrade on: a thing that went missing before it comes back as
  a new one (#97).
- **Not this thing: split it off** on the page, and `x` in the console, split off the record you pick. They could leave it in place and split off another, because only one other record was kept apart from it. A split now keeps the record apart from every other one, shows as one row in History and is taken back by one undo, which also gives back a "same" decision the split set aside. Decisions made before are read as they were. `POST .../entities/<id>/split` and `Lattice.split` do the same. An automatic join no longer brings together what someone decided is different: the pair waits in the queue. Before going back to an earlier version, undo the splits made since: [Upgrading](docs/how-to/install.md#upgrading) has the steps, with a backup and a trial on a copy (#86).
- In the terminal console, `x` with a number splits off the record the open tab shows beside that number. On Tree and Neighbors the list wasn't read again after a split, so a second split by number could take another record. A split or a set value now updates every pane that shows the thing (#85).
- The terminal console's detail panes on Entities, Tree and Neighbors each show their own tab's thing after a refresh or a join. One tab's details could stop another's from loading, which left a blank pane, or the thing as it was before. A thing that can't be read says so in its pane (#81).
- In the terminal console, `n`, `e`, `x` and `j` act on what the open tab shows. A refresh on Entities could point them at another thing, and on coming back to a tab they acted on the thing last shown elsewhere. A refresh, and a join, now keep the Entities tab on the same thing, and a join in the queue puts it on the joined one, listed first when a search leaves it out (#72).
- Lattice doesn't start when `--config` or `LATTICE_CONFIG` names a file that isn't there. It used to ignore the path without a warning, which could leave it open to anyone. With no file named, it still runs from the environment alone. The systemd unit names `/etc/lattice/config.yaml`, so an install without that file needs one, even empty, before it is upgraded. The Docker image no longer sets `LATTICE_CONFIG`, so it runs without a file too, and still reads one mounted at `/etc/lattice/config.yaml` (#74).
- A search for several words finds a thing that has each of them somewhere, in any order, so "kitchen lights" finds `light.kitchen_lights`. It used to need the words exactly as typed (#75).
- `deploy/docker-compose.lake.yml` doesn't start Lattice while `LATTICE_TOKEN` is blank or missing in `lake.env`, which left the API open. Every command on that file now needs `--env-file lake.env`, as its instructions already say. The console there still opens without a sign-in (#77).
- Lattice doesn't start when its config file sets `auth.protect_reads: true` or lists `auth.clients` and every token's variable is unset or empty. It used to start and let anyone read and write. A file with only `auth.token_env` still runs open without a token (#62).
- The terminal console's Neighbors tab says how to pick a thing when none is picked yet, instead of opening blank (#63).
- A thing that two sources put under the same parent is one child in the hierarchy tree, one in its counts, and one path, not one for each source. With several levels said twice, `path` could fill its 20 paths with copies and leave out a second parent (#59). The Neighbors tab, `lattice neighbors` and the web map draw such a link once too, and an entity's relations name their source when there are several.
- VS Code picks this folder's own `.venv`: the dev kit no longer sets `python.defaultInterpreterPath` to `${workspaceFolder}/...`, which reported an invalid interpreter in the multi-root workspace, and the dev container writes `/workspaces/ops-os.code-workspace` (areed145/relay#133).

### Added

- `v` on the terminal console's Neighbors tab draws the thing and what it connects to: what points at it on the left, what it points at on the right, each line named after its relation. `enter` goes on to the thing picked (#67).
- `v` on the terminal console's Tree tab draws the hierarchy as a map: the selected thing, what it is under and what is under it, each in its own color, with a caption that says both in words. At a phone's width the map is an indented list. A big hierarchy opens from the top down while there is room, and counts the rest (#66).
- `where` on an ontology hierarchy keeps only the relations whose attributes have a value it names, such as `where: {connection: [ethernet, wi-fi]}` (#66).
- `GET .../hierarchies` and `.../check` say how many things have no place in the hierarchy (`outside`), and `.../tree` takes `?nodes=` for at most about that many things (#66).
- `0` in the terminal console goes to another piece's, in the same browser tab, once `OPS_OS_LINKS` says where the pieces are
  (areed145/relay#193, #57). A phone's key bar has a button for it.
- The console in the browser: `lattice serve` serves it at `/` with textual-serve, on a computer or a phone, and the page moves to `/web`. `console.on`, `console.sign_in` (`LATTICE_CONSOLE_SIGN_IN`) and `console.limit` set how; the lake asks for no sign-in. `lattice --tab NAME` opens on a tab, and the console fits 48 columns (#54).
- `deploy/docker-compose.lake.yml`: Lattice at the lake house, on the Relay hub's Docker network, so Relay can put
  Lattice ids on its messages and Lattice's events go out on Relay (#52).
- `impact` on ontology relations: `upstream` when the thing a relation points at can bring this one down (`powered_by`),
  `downstream` when it is the one brought down (`flows_to`). `GET /api/ns/<ns>/entities/<id>/impact` (and
  `Lattice.impact` in the Python client) walks those relations either way, so Sigint can tell a knock-on alarm from its cause and Dispatch
  can say what a case affects (areed145/relay#98).
- The shared developer kit's work tracking: bug and gap issue forms, a pull request template that links its issue, a Triage workflow that keeps the `needs triage` label honest, a Drills workflow that runs the five drills in `relay/drill/` against each change, and a shorter "Working here" section in `CLAUDE.md`.
- Events on Relay: with `relay.url` set, `lattice serve` publishes mints, merges, splits and retirements as
  `lattice.<site>.entity.*` and review pairs as `lattice.<site>.review.added` and `.closed`, in order, from the event
  tables as an outbox, resuming where it stopped after an outage (Ops OS #9). Kind schemas are in `kinds/lattice.yaml`.
