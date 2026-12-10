# Experiments

One row per experiment. A report lives on the workspace branch `exp/<slug>`
while the experiment runs, and here once it is answered. The branch keeps
the commit combination.

| Experiment | Question | Repositories | Status |
| ---------- | -------- | ------------ | ------ |
| [spec-build](spec-build.md) | Does PyPSA PR 2128 work with the linopy and mathspec heads? | PyPSA, datarecord | answered |
| [spec-on-datarecord-backend](spec-on-datarecord-backend.md) | Can the spec build run on a lazily opened datarecord record, and do DuckDB relations beat pandas as the carrier? | PyPSA | superseded by [spec-on-record](spec-on-record.md) |
| [spec-on-record](spec-on-record.md) | Can the spec build read a lazily opened record, and hand linopy the record's tables directly? | PyPSA, linopy | answered |
| [spec-on-record-fast](spec-on-record-fast.md) | With a careful implementation, does the direct DuckDB path of the spec build beat pandas? | PyPSA | answered |
| [cold-start](cold-start.md) | How much of the fixed cost of opening a record and building its model in a fresh process can go, without an on-disk cache? | PyPSA, mathspec, datarecord | answered |
| [flat-entity-parity](flat-entity-parity.md) | Can one flat spec over `entity`, fed from a v2 `WorkingRecord`, cover everything `n.optimize()` on PyPSA v2 builds, and at what cost in lines, memory and build time? | PyPSA, linopy, datarecord, mathspec | answered |
