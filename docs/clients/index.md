# Writing a client

A client is whatever knows a domain: it reads its sources, turns what they say into records and relations, and
pushes them into its namespace. Lattice ships no connectors. They live with the project that needs them, next to
the knowledge they encode.

```mermaid
sequenceDiagram
  participant C as Client
  participant L as Lattice
  C->>L: PUT /ontology (kinds, identifiers, priorities)
  loop every sync
    C->>L: POST /records {source, replace: true, records}
    C->>L: POST /relations {source, replace: true, relations}
  end
  C->>L: GET /lookup, /entities, /neighbors, /graph
  C->>L: GET /events?since=n (ids that merged or split)
```

## A good connector

- **Owns its ontology.** Keep it in the client's repository and `PUT` it at start-up (or list it in Lattice's
  config as an `ontology_file`).
- **Sends one source at a time, all of it.** `replace: true` makes the batch the source's full set, so a removed
  record or retired asset disappears without the client tracking deletions. Unchanged records cost nothing.
- **Uses the source's own stable key.** A registry id, not a name. When a key does change, send the old one in
  `previous_keys`.
- **Canonicalizes identifiers itself.** Lattice's `normalize` steps cover case and punctuation. Anything that needs
  domain knowledge (a tag grammar, a hostname from an FQDN) belongs in the client.
- **Marks weak evidence as weak.** A shared name or IP address is a reason to ask, not to merge: make those schemes
  `suggest` or `lookup`.
- **Writes relations against records or identifiers.** `from: "crm:<contact id>"` keeps working after the contact
  merges with another source's copy.
- **Follows the events.** A client that stores Lattice ids reads `/events?since=` and rewrites ids that merged.

| Client | Namespace | Page |
|---|---|---|
| Homelab | `homelab` | [Homelab on Lattice](homelab.md) |
| Fuzer | `plant` (one per asset register) | [Fuzer on Lattice](fuzer.md) |
