# Use cases

Three use cases with example data, run through Lattice's onboarding, discovery and review workflows by one harness
that knows no domain. The write-up, with results, is [docs/workflows/use-cases.md](../../docs/workflows/use-cases.md).

| Directory | Namespace | What it is |
|---|---|---|
| [`homelab/`](homelab/) | `homelab` | Devices, sensors, servers and the network in the Lake and Hewie houses |
| [`fuzer/`](fuzer/) | `plant` | Fuzer's oil and gas asset register: matching, NER mentions and linking, the physical graph, maintenance |
| [`customers/`](customers/) | `customers` | Customer 360: people and organizations across six systems |

Each directory has the same shape:

```
ontology.yaml        the namespace's ontology, as its client would keep it
scenario.yaml        when review happens, known decisions, overrides, and what must hold at the end
generate.py          writes data/ (the same files every time)
data/NN-name/<source>.json      one source's full set at one sync
data/external/<system>.json     references an outside system holds, and the thing each should name
data/truth.json      which real thing each record describes (never sent to Lattice)
```

```bash
python examples/usecases/harness.py -v              # all three, in one in-process Lattice
python examples/usecases/fuzer/generate.py          # rewrite one use case's data after changing its generator
```

In a scenario, `@<thing>` names the records of one thing in the truth, and `@<thing>#<source>` only that source's.
