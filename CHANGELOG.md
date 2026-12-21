# Changelog

All notable changes to Lattice. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- The shared developer kit's work tracking: bug and gap issue forms, a pull request template that links its issue, a Triage workflow that keeps the `needs triage` label honest, a Drills workflow that runs the five drills in `relay/drill/` against each change, and a shorter "Working here" section in `CLAUDE.md`.
- Events on Relay: with `relay.url` set, `lattice serve` publishes mints, merges, splits and retirements as
  `lattice.<site>.entity.*` and review pairs as `lattice.<site>.review.added` and `.closed`, in order, from the event
  tables as an outbox, resuming where it stopped after an outage (Ops OS #9). Kind schemas are in `kinds/lattice.yaml`.
