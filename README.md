# energy-stack-lab

A workspace for experiments that change several packages of the PyPSA stack
at once: [mathspec](https://github.com/energy-models/mathspec),
[linopy](https://github.com/PyPSA/linopy),
[datarecord](https://github.com/energy-models/datarecord) and
[PyPSA](https://github.com/PyPSA/PyPSA). Each experiment ends in a plan of
upstream pull requests. No package code lives here.

## Set up

```bash
git clone --recurse-submodules https://github.com/FabianHofmann/energy-stack-lab
cd energy-stack-lab
uv sync
```

Clone the submodules with full history. `pypsa` and `linopy` read their
version from git tags, and a shallow clone makes them fail the version
checks of the packages that depend on them.

## Work here

[`AGENTS.md`](AGENTS.md) describes the stack, the rules and how an experiment
runs. [`experiments/`](experiments/) lists the experiments.
