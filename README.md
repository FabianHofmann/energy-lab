# energy-lab

A workspace for experiments that change several packages of the PyPSA stack
at once: [mathspec](https://github.com/energy-models/mathspec),
[linopy](https://github.com/PyPSA/linopy),
[datarecord](https://github.com/energy-models/datarecord) and
[PyPSA](https://github.com/PyPSA/PyPSA). Each experiment ends in a plan of
upstream pull requests. No package code lives here.

## Goals

Every experiment tests the stack against three goals:

1. **Strict separation of responsibilities.** Each package owns one thing
   and knows nothing it does not need.
2. **Lean data pipelines.** Data crosses each package boundary once, in one
   format, with no detour.
3. **Clear compatibility layers.** Each boundary between two packages is one
   public, documented and tested interface, used the same way on both sides.

What each package owns:

| Package      | Owns                                                 | Does not own                 |
| ------------ | ---------------------------------------------------- | ---------------------------- |
| `mathspec`   | what a model means, and which tables it needs        | data, building, solving      |
| `datarecord` | storing, versioning and serving data                 | model building, domain logic |
| `linopy`     | building and solving a model from a spec and tables  | storage, domain logic        |
| `pypsa`      | the power-system domain: its spec and its user API   | storage, solver internals    |

## Set up

```bash
git clone --recurse-submodules https://github.com/FabianHofmann/energy-lab
cd energy-lab
uv sync
```

Clone the submodules with full history. `pypsa` and `linopy` read their
version from git tags, and a shallow clone makes them fail the version
checks of the packages that depend on them.

## Work here

[`AGENTS.md`](AGENTS.md) describes the stack, the rules and how an experiment
runs. [`experiments/`](experiments/) lists the experiments.
