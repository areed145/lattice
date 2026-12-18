# Workflows

Lattice does the same job in any domain: several systems describe the same things, and you want one answer. The
work around it follows the same three loops wherever you use it.

```mermaid
flowchart LR
  O[Onboard a source<br/>ontology, first sync,<br/>check and tighten] --> D[Discovery<br/>scheduled full syncs,<br/>automatic joins]
  D --> R[Review<br/>suggestions, issues,<br/>conflicts]
  R -->|decisions and overrides<br/>survive every sync| D
  D -->|a new system| O
```

| Workflow | When | Who |
|---|---|---|
| [Onboard a source](onboarding.md) | A new system, or a new client with its own namespace | Whoever writes or runs the connector |
| [Automated discovery](discovery.md) | Every sync, on a schedule, with nobody watching | The connector |
| [Review](review.md) | When the Suggestions or Issues counts go up | Whoever knows the things being described |

The [user guides](../guides/index.md) walk all three, step by step with the command line, on three use cases:
a homelab, an asset register and a customer register.

[Three use cases, tested](use-cases.md) runs the homelab, Fuzer and a customer register through all three loops,
in one Lattice, and scores every step.

The screenshots on these pages come from the asset register on the [Screens](../screens/index.md) page: an ERP,
a maintenance system, an inventory scanner and purchasing, each knowing part of the picture.
