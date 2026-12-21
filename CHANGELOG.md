# Changelog

All notable changes to Lattice. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- Events on Relay: with `relay.url` set, `lattice serve` publishes mints, merges, splits and retirements as
  `lattice.<site>.entity.*` and review pairs as `lattice.<site>.review.added` and `.closed`, in order, from the event
  tables as an outbox, resuming where it stopped after an outage (Ops OS #9). Kind schemas are in `kinds/lattice.yaml`.
