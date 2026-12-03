# spec-on-record-fast: the classic build on PyPSA and linopy `master`

Question: how fast is the model build on the upstream masters, for the
synthetic network of `sweep.md`? Build A (spec formulation, network in
memory) took 8.3 s and 3272 MB at 300 × 4380.

Answer: **master's classic build is about twice as fast and needs less than
half the memory.** At 300 × 4380 it takes 4.3 s and 1507 MB from memory,
4.7 s and 1519 MB from a netCDF file.

Labels: *ran* = measured here; *read* = from a file or the code;
*inferred* = a conclusion not tested directly.

Code: PyPSA `master` at `7cd33f3` (1.4.0.post1.dev89), linopy `master` at
`77c9388` (0.10.0.post1.dev128), in a separate venv with git worktrees in
the scratchpad. Python 3.13.18, pandas 3.1.2, numpy 2.5.5, xarray 2026.9.0,
polars 2.2.0, scipy 1.18.1: the same versions as the workspace env. 4 CPUs,
15 GB, one timing job at a time. Raw runs and both envs: `master.json`.

```bash
MASTERS/.venv/bin/python experiments/spec-on-record-fast/master.py sweep --work DIR
MASTERS/.venv/bin/python experiments/spec-on-record-fast/master.py report
```

Protocol of the old harness: a fresh process per run, `consistency_check=False`,
no solve. Time counts from after the imports; total = load (generate or open)
+ `create_model`. MB = peak RSS minus RSS after the imports. Each cell is the
minimum of 3 runs; the range is over the 3 runs. Series density only.

| Path | What it is |
| ---- | ---------- |
| M-mem | `synthetic.network(...)` in memory, classic `create_model` |
| M-nc | the same network exported to netCDF beforehand (untimed), then `pypsa.Network(path)` + classic `create_model` |

## Results

| buses × snapshots | variables | constraints | M-mem total s | M-mem build s | M-mem MB | M-nc total s | M-nc open s | M-nc build s | M-nc MB | A total s | A MB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 × 168 | 12 798 | 29 766 | 0.66 (0.66–0.75) | 0.43 | 8 | 0.91 (0.91–1.03) | 0.48 | 0.44 | 16 | 2.98 | 30 |
| 50 × 730 | 281 200 | 654 230 | 0.75 (0.75–0.77) | 0.54 | 45 | 1.05 (1.05–1.06) | 0.48 | 0.55 | 53 | 2.92 | 114 |
| 100 × 1460 | 1 123 040 | 2 612 240 | 1.07 (1.07–1.09) | 0.81 | 167 | 1.28 (1.28–1.39) | 0.49 | 0.78 | 176 | 3.45 | 383 |
| 300 × 2190 | 5 057 610 | 11 756 820 | 2.30 (2.30–2.86) | 1.91 | 758 | 2.43 (2.43–2.98) | 0.57 | 1.86 | 767 | 5.36 | 1668 |
| 300 × 4380 | 10 114 320 | 23 512 740 | 4.27 (4.27–4.44) | 3.73 | 1507 | 4.71 (4.71–5.22) | 0.81 | 3.77 | 1519 | 8.30 | 3272 |

The A columns are the minima recorded in `sweep.json` by the earlier
session (PyPSA `5c86655`, linopy `206f3f4`), not re-measured here.
M-mem and M-nc build the same model sizes at every point.

## Findings

1. (ran) At 300 × 4380, master builds from memory in 4.27 s and 1507 MB;
   the run spread is 0.17 s.
2. (ran + read) Against build A's recorded 8.30 s and 3272 MB, master is
   1.9× faster and uses 54 % less memory. At small sizes the gap is larger:
   0.66 s against 2.98 s at 10 × 168.
3. (read) M-mem has the same number of variables and constraints as A at every
   size (A's counts from `sweep.json`). Only the totals were compared, not the
   models themselves.
4. (ran) Reading the netCDF file costs 0.5–1.0 s and about 10 MB; the build
   after it takes the same time as from memory.
5. (ran) M-nc at 300 × 4380 is 4.71 s, faster than every record path of
   `sweep.md` (best: H, 10.8 s) by more than 2×.
6. (inferred) A has a fixed cost of about 2.4 s that master does not have:
   at 10 × 168 the build is 2.81 s for A and 0.43 s on master. The gap grows
   from 2.4 to 4.1 s with size, so the spec build is also slower per unit of
   model, not only by a constant.
7. (inferred) This compares formulations and branches at once. The classic
   build on the experiment branch was not measured, so this table cannot say
   how much of the gap the spec formulation causes and how much the other
   branch changes cause.

## Confounds

- A is from an earlier session; this session ran only the masters. Same
  machine type, but not the same session.
- The two envs share every third-party version of the stack. The master
  env first resolved xarray 2026.12.0, geopandas 1.2.1, highspy 1.16.1 and
  rapidfuzz 3.14.7; these were pinned down to the workspace's versions. The
  workspace env has extra packages (duckdb, pydantic, pyyaml); A imports
  them before the clock starts.
- A's child imports more modules (datarecord, duckdb, the spec record
  module). Its RSS after imports is higher, but MB subtracts it.
- `synthetic.py` ran unchanged on master.
