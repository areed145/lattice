# Customer 360 guide

Customer master data, the most common job for an entity resolution service: one record for each person and each
company, across six systems that each key them their own way. By the end, duplicates are joined, namesakes and
subsidiaries are kept apart, who works where is dated, a curated tier sits on top of the sources, and a customer
who asked to be forgotten is retired.

| Source | What it knows |
|---|---|
| `crm` | Accounts (some entered twice by different reps) and contacts, with who works where |
| `billing` | Legal customers (tax id, customer number), billing accounts and billing contacts |
| `support` | Help desk users by email (some personal addresses) and organizations by domain |
| `shop` | Online shop customers: consumers, and business contacts buying for themselves |
| `marketing` | Newsletter subscribers: an email address and a name |
| `dnb` | A company data provider: DUNS, tax id, legal name and the corporate family |

Orders, invoices and tickets stay in their own systems. They keep a reference (a customer number, an email, a
CRM id) that Lattice resolves.

```bash
cd examples/usecases/customers
export LATTICE_NAMESPACE=customers
```

The commands below send data and check the ontology. Everything you read and answer by hand happens in the
console: run `lattice` in a second terminal, and keep it open. [The console](../../reference/console.md) lists
every key.

## 1. Onboard

### Apply the ontology, with strict off

Three kinds (person, organization, account) and four relation types (`works_at`, `contact_for`, `owns`,
`subsidiary_of`). Email, domain, tax id, DUNS and customer number match exactly; a name matches when it's close
enough once "Inc." and "Ltd" are stripped; a phone number only finds things, because people share them.

```bash
sed -i 's/^strict: true/strict: false/' ontology.yaml
lattice ontology apply ontology.yaml
```

![lattice ontology apply](../../assets/cli/customers-apply.svg)

### Preview and send the first sync

```bash
lattice sync data/01-first --dry-run
```

![lattice sync --dry-run](../../assets/cli/customers-first-dry.svg)

```bash
lattice sync data/01-first
```

![lattice sync](../../assets/cli/customers-first-sync.svg)

1,094 records became 573 entities. The CRM's duplicate accounts joined on their domain (`www.` is normalized
away), and a person known to billing, the CRM and the help desk joined on their email.

### Read the ontology report

![lattice ontology check](../../assets/cli/customers-report.svg)

### Read the issues

`4` then `i` in the console shows the issues:

![The console's issues](../../assets/cli/customers-issues.svg)

None: no two records share one identifier and disagree on another. That doesn't make every join right. A CRM
account that has only a website joins whatever else has that website, and step 3 catches the ones that are wrong.

### Read the hierarchy

The ontology declares one hierarchy, `corporate`: a company's parent is the company it's a `subsidiary_of`, and a
company has at most one. Below the issues, the same tab checks it: twelve companies in six families, one level
deep, no problems. A company the data provider put under two parents would be listed there.

### Go live

```bash
sed -i 's/^strict: false/strict: true/' ontology.yaml
lattice ontology apply ontology.yaml
```

![Strict on](../../assets/cli/customers-live.svg)

`5` in the console draws what's now in force, with what the data uses next to each part; scroll down for the
schema, every kind with the relations leaving it.

![The console's Ontology tab](../../assets/cli/customers-ontology.svg)

87 suggestions are waiting already: people and companies that only a name connects.

## 2. Discover

### The next sync

```bash
lattice sync data/02-next-week --dry-run
```

![lattice sync --dry-run, a week later](../../assets/cli/customers-sync-dry.svg)

The CRM updates one contact (`~1`): she changed her surname, and her email didn't change, so she stays one entity
and nothing about her shows in the change table. Three subscribers, ten shoppers and two help desk users are new;
some join a person Lattice already knows by email, and ten are minted.

```bash
lattice sync data/02-next-week
```

![lattice sync, a week later](../../assets/cli/customers-sync.svg)

The events name each new person and the source that brought them:

```bash
lattice events --since 573 --limit 14
```

![lattice events](../../assets/cli/customers-events.svg)

A month later, a contact changes jobs (the CRM closes her old contact and opens a new one at her new company), and
a consumer asks to be forgotten: the shop and the newsletter remove her. That sync goes the same way
(`lattice sync data/03-next-month`).

### Look at one person

In the console, `2` opens the Things tab, and `/` searches it: `Kofi Novak` and Enter.

![The console's Things tab, searched for Kofi Novak](../../assets/cli/customers-find.svg)

Kofi Novak is three entities: the old CRM contact at Northwind Holdings, the new one at Oakridge Analytics, and a
shop account with a personal email. No identifier connects them; review will.

`g` and `crm:CON-10052` opens the old CRM contact with its neighbors: each relation type and direction, then the
things at the end of it, with the contact itself on the right.

![A thing's neighbors in the console](../../assets/cli/customers-neighbors.svg)

### Corporate families

Every company shows its place in its family above its values, from the ultimate parent down. Billing's account for
the UK arm of Lucerne Health (`g`, then `billing:CUST-C200073`):

![The console: Lucerne Health UK and its family](../../assets/cli/customers-path.svg)

The Tree tab (`3`) starts from the tops: the six parents, each with its UK subsidiary.

![The console's Tree tab](../../assets/cli/customers-tree.svg)

### Home

![The console's Home tab](../../assets/cli/customers-home.svg)

The sources table on the Home tab (`1`) shows the month's last sync: the CRM opened the new contact and closed the old one (`+1 ~1`), and
the shop and the newsletter each removed the erased consumer (`-1`). 89 suggestions wait.

## 3. Review

### Accept the clear ones by rule

Many suggestions are one company written two ways: `Harbor Energy Ltd` in billing, `Harbor Energy` in the CRM. Names
are compared with the legal suffix stripped, so these are equal. Accept the pairs that are each other's clear best
match, after a dry run:

```bash
lattice accept --kind organization --dry-run
lattice accept --kind organization
```

![lattice accept](../../assets/cli/customers-accept.svg)

27 companies joined. The 19 that fit the rule but have a rival (two CRM accounts both called `Alpine Logistics`, say)
are left for review. A second rule joins newsletter subscribers to the person of the same name, when that's the
only person it could be:

```bash
lattice accept --source marketing --kind person
```

That joins 14 more. A rule for every person with the same name would be wrong: there are two John Smiths. Check
each rule's dry run against what you know before running it.

### The review queue

`4` in the console:

![The console's Review tab](../../assets/cli/customers-queue.svg)

The queue is every open suggestion, surest first, with how it splits: by confidence band, by kind and by source,
and the highlighted pair's two sides below. All 47 rest on a name. Filter it to work one slice at a time, such as
the people whose names are only alike: `/`, then `kind=person band=medium`.

![The console's Review tab, a slice](../../assets/cli/customers-queue-slice.svg)

Hana and Ana Kowalski, Sara and Tara Trujillo: one letter apart, and most likely different people. `sort=uncertain`
in the filter (or `o`) puts the pairs nearest an even chance first.

!!! note "Who works the queue is not Lattice's business"
    The queue says which identity questions are open, how sure Lattice is, and what each is about. Assigning them to
    people, due dates and reminders belong to a work system that reads `GET /review` or follows
    `GET /review/changes` (see [below](#follow-the-queue-from-a-work-system)).

### Answer the rest

`s` says the highlighted pair is the same thing, `d` that it's different, `k` skips it and `u` undoes your last
answer.

![The console's Review tab after two answers](../../assets/cli/customers-review.svg)

Look past the name to what else each side holds: a phone, a city, a company. A newsletter subscriber with a
personal address may well be the CRM contact of the same name; two John Smiths at different companies are not one
person. After joining a company across billing, the CRM and the data provider, the joined company keeps the name
the ontology's priorities chose; `e` sets another for good.

!!! tip "About 45 answers"
    The two rules settled 41 pairs, which leaves about 45 answers, down from 85. Every answer is kept the moment
    you give it, so work in sittings: `q`, and come back later.

### Follow the queue from a work system

Every pair that opens or closes in the queue is a change with a sequence number, and a close says why: `joined`,
`kept_apart`, `changed` (one side merged into something else) or `no_longer_suggested`, with the decision or sync
that caused it. The accept rules above closed these:

```bash
lattice events --queue --since 89
```

![lattice events --queue](../../assets/cli/customers-queue-changes.svg)

A work system that turns review into tasks follows these changes, `--follow` from the command line or
`GET /review/changes?since=` over the API, and closes its own tasks to match.

### Check the joins

Joins on an exact identifier can still be wrong when a source reuses one. On the Things tab, `c` puts the joined
entities with the most disagreement first, each with its records numbered:

![The console's Things tab with c](../../assets/cli/customers-joins.svg)

Each UK subsidiary was entered in the CRM with its parent's website, so the domain joined it to the parent. `x`,
then `3` and Enter, splits the UK record off, and the data provider's `subsidiary_of` relation links it to its
parent instead. Further down the list, two people who share billing's `ap@` mailbox are split the same way. The
History tab (`6`) lists every decision, and `z` takes one back:

![The console's History tab](../../assets/cli/customers-decisions.svg)

### Curate

Tier and account manager are decisions the business makes, not facts any source holds: `g` and
`billing:CUST-C900002`, then `e` to open the account, and `enter` on **+ another value** for `tier` (`strategic`) and again
for `account_manager` (`jlee`).

![The console: the account with its values set by hand](../../assets/cli/customers-set.svg)

## 4. Fix at the source, then re-sync

After review, the connector sends shared mailboxes such as `ap@` as a lookup-only scheme, so they find people
without proving two people are one.

```bash
lattice sync data/04-fixes
```

![The fixes sync](../../assets/cli/customers-fixes.svg)

Billing's two records change, and no id moves: the decisions made in review already split those people.

![The issues after the fixes](../../assets/cli/customers-issues-after.svg)

The same sync again changes nothing:

![The same sync again](../../assets/cli/customers-resync.svg)

![No events](../../assets/cli/customers-resync-events.svg)

### Where it ended

![Kofi Novak, after review](../../assets/cli/customers-show-final.svg)

Kofi Novak is one person: both CRM contacts and the shop account. `works_at` is dated, so Northwind Holdings is
right until October and Oakridge Analytics after it. The former ids still resolve to this entity, so an order or a
ticket that kept one isn't lost. The ● values are the CRM's two contacts disagreeing on title and status, the old
and the new job.

```bash
lattice events --entity crm:CON-10052
```

![lattice events --entity](../../assets/cli/customers-history.svg)

Kofi Novak's history: three ids minted as the records arrived, then two decisions in review that merged them.

![The console's Home tab, at the end](../../assets/cli/customers-final.svg)

512 entities for 512 real people, companies and accounts. The erased consumer's records left with the sources
that held them, and her entity was retired with an event, so every system that kept her id can follow.

`3` opens the corporate families, with the selected company and its place on the right:

![The console's Tree tab](../../assets/cli/customers-tui-tree.svg)

## Next

- [Review](../../how-to/review.md): the same decisions from the web UI.
- [Three use cases, tested](../../project/use-cases.md): what each situation in the data is testing, and the scores.
