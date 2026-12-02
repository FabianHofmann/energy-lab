# spec-on-record: does the record path save time or memory?

Question: with the spec formulation, does building from a record, lazily
(B) or with plain keys handed to linopy as DuckDB relations (C), save time
or memory against the in-memory build (A)?

Answer: no. On this synthetic network, B costs about 2 to 3 s more than A
and 67 to 97 MB more peak memory, at every size. C costs 2 to 4 times A's
time and twice its build memory. The input data is at most 4 % of the build's
memory, so no read path could save much here; the linopy model dominates.

Code: PyPSA `exp/spec-on-record` at `9104840f`, linopy at `658bed03`,
datarecord at `c7264478`, mathspec at `1ea31a70`. Python 3.13.18, duckdb
2.0.0, polars 2.2.0, xarray 2026.9.0, pandas 3.1.2, numpy 2.5.5. 4 CPUs,
15 GB, nothing else running.

Run:

```bash
uv run python experiments/spec-on-record/sweep.py check     # A == B == C at 10 x 48, every density
uv run python experiments/spec-on-record/sweep.py sweep --work DIR   # appends to sweep.json
uv run python experiments/spec-on-record/sweep.py report    # the tables below
uv run python experiments/spec-on-record/sweep.py profile 300 4380 --out DIR
uv run python experiments/spec-on-record/sweep.py summarise DIR/profile-*.prof
```

## Method

- **Network** (`synthetic.py`): N buses on a ring plus N/2 random chords
  (lines), N/5 DC links between random bus pairs, per bus a solar, a wind
  and a gas generator (renewables extendable), a load and an extendable
  battery storage unit. Hourly snapshots from 2030-01-01. Seed 0. PyPSA's
  tests and linopy's benchmarks hold no scalable PyPSA generator (the
  linopy benchmark `pypsa_scigrid.py` slices SciGrid-DE), so it is new.
- **Paths.** All three call `n.optimize.create_model(consistency_check=False)`
  with `pypsa.options.params.optimize.formulation = "spec"`, no solve.
  - A: `synthetic.network(...)` in memory.
  - B: `pypsa.Network(record)` on a record written by `n.export_to_datarecord`.
  - C: as B, inside `pypsa.optimization.spec.record.direct()`.
- **What still runs** with `consistency_check=False`: the spec build's own
  `check()` (`optimization/spec/checks.py:228`: invariants, deprecations,
  modules, cyclic storage, energy limits, piecewise, objective) and
  `n.calculate_dependent_values()` (`spec/build.py:120`).
- **Process.** Each build runs in a fresh Python process. The child times
  imports, load (A: generate; B, C: open the record) and build with
  `time.perf_counter`. It reads RSS (`/proc/self/status` VmRSS) after
  imports and after load, and peak RSS (`ru_maxrss`) after the build.
  *Build MB* = peak − RSS after imports, so it includes the loaded network.
  *Load MB* = RSS after load − RSS after imports. Every child imports the same
  modules (pypsa, linopy, datarecord, duckdb, the record module): 1.7 s,
  367 MB.
- **Runs.** 3 per point, paths interleaved (A, B, C, A, ...). Tables give the
  minimum. The largest spread of a build time is 2.1 s (B, 300 × 4380), then
  1.3 s (C, 300 × 4380); 16 of 21 (point, path) pairs spread under 0.7 s. Peak RSS varies
  by at most 1.4 %.
- **Records** are written once per point by a separate process (`_export`);
  export time is one run.

### Density variants

| variant | `p_max_pu` | `marginal_cost` | load `p_set` | in the record |
| --- | --- | --- | --- | --- |
| series | hourly for solar, wind | hourly, every generator | hourly, every load | long rows: unit × snapshot for each of the three (at 100 × 1460: 292 000, 438 000, 146 000 rows) |
| broadcast | static | static | static | one row per unit |
| sparse | static | static | static | as broadcast, plus `ramp_limit_up` and `ramp_limit_down` as hourly series on 10 % of generators |

`Generator_ramp_limit_up` and `_down` are declared `missing: absent`
(`optimization/spec/traits/ramping.yaml:43,49`). Not set means no ramp row.
The sparse variant adds 87 540 constraints at 100 × 1460.

## Equality

`sweep.py check` at 10 buses × 48 snapshots: A == B and A == C
(`linopy.testing.assert_model_equal`, before any solve) for series,
broadcast and sparse. Ran. In C, 69 keys go direct in every variant,
including `Generator_p_max_pu`, `Generator_marginal_cost`, `Load_p_set`,
`Generator_ramp_limit_up` and `_down`. 118 keys stay on pandas because
they are `@source` (121 in sparse), 21 because their component is not in the
record, 2 rewritten, 1 filled. Ran. The series model solves with HiGHS
(status ok). Ran.

## Size sweep (series)

Times in s, memory in MB. Open = `pypsa.Network(record)`, the minimum
over B and C.

| buses × snapshots | variables | export | open | A build | B build | C build | A MB | B MB | C MB | A load MB | B load MB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 × 168 | 0.01 M | 3.0 | 0.9 | 2.8 | 4.8 | 6.0 | 35 | 102 | 136 | 3 | 77 |
| 50 × 730 | 0.28 M | 3.5 | 0.9 | 2.9 | 5.0 | 6.9 | 120 | 192 | 334 | 7 | 78 |
| 100 × 1460 | 1.12 M | 2.8 | 0.9 | 3.3 | 5.3 | 8.9 | 388 | 468 | 906 | 18 | 80 |
| 300 × 2190 | 5.06 M | 3.5 | 1.0 | 5.4 | 7.6 | 18.5 | 1673 | 1764 | 3600 | 57 | 80 |
| 300 × 4380 | 10.11 M | 3.8 | 0.9 | 7.6 | 10.4 | 29.7 | 3277 | 3374 | 6876 | 117 | 87 |

Records are 0.14 to 15 MB on disk. Generating A's network takes 0.2 to
0.5 s. C's load MB equals B's within 3 MB.

## Density sweep (100 buses × 1460 snapshots)

| variant | constraints | record MB | export | open | A build | B build | C build | A MB | B MB | C MB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| series | 2.61 M | 1.89 | 2.8 | 0.9 | 3.3 | 5.3 | 8.9 | 388 | 468 | 906 |
| broadcast | 2.61 M | 0.15 | 2.9 | 0.9 | 3.2 | 5.1 | 8.7 | 383 | 459 | 909 |
| sparse | 2.70 M | 0.74 | 2.7 | 1.0 | 3.5 | 5.5 | 9.6 | 483 | 555 | 1002 |

## Profiles

cProfile, one build each, series at 300 × 4380 and at 10 × 168, each in its
own process. Profiled times are 1.3 to 3 times the plain ones. Files:
`/tmp/claude-0/-home-user/3e4805de-81f3-5012-9f25-4779ebe7ad2a/scratchpad/profile-{A,B,C}-{300x4380,10x168}.prof`
(the A profiles ran in one process, so the 300 × 4380 one has the spec
cached; the B and C ones do not).

Cumulative time at 300 × 4380 (s):

| step | layer | A | B | C |
| --- | --- | --- | --- | --- |
| whole build | | (8.5, spec cached) | 17.6 | 39.5 |
| `build_spec`: render and lower the spec (pyparsing, pydantic) | pypsa / mathspec | (5.8 at 10 × 168) | 5.8 | 5.9 |
| `check()`, mostly `_check_invariants` | pypsa | 0.1 | 2.0 | 2.0 |
| `NetworkSources.__getitem__` | pypsa sources | 0.9 | 2.2 | 0.7 (pandas keys) |
| `RecordSources.__getitem__` (build the relations) | pypsa sources | – | – | 2.5 |
| `attach.read` (read every source) | linopy attach | 0.8 | 1.8 | 23.5 |
| of which `from_arrow_c_stream` (polars pulls 69 DuckDB streams, which runs their queries) | datarecord+duckdb / polars | – | – | 16.7 |
| of which duckdb `_seam.submit` (other query runs) | datarecord+duckdb | – | – | 5.7 |
| linopy `_constraints` | linopy | 5.9 | 6.7 | 15.2 (reads included) |

Self time by layer, 300 × 4380:

| layer | B | C |
| --- | --- | --- |
| C extensions and stdlib (pyparsing, pydantic, polars' Arrow read) | 6.6 | 21.1 |
| datarecord+duckdb | 2.3 | 8.5 |
| linopy | 3.3 | 4.0 |
| numpy | 1.7 | 2.1 |
| mathspec | 1.1 | 1.2 |
| xarray | 1.1 | 1.0 |
| pandas | 0.9 | 1.0 |
| pypsa | 0.4 | 0.3 |

Headline per path:

- **B:** the same build as A plus reading the record into pandas: `check()`
  reads the static tables (`lazy.py:128 static`, 1.4 s) and the providers
  read the series (`lazy.py:184 dynamic`). About 2 s of extra cost that
  barely grows with size. At 10 × 168 the spec render (`build_spec`, 5.8 s
  profiled) is more than half of every build.
- **C:** 60 % of the build is linopy reading the 69 direct relations. Each
  read runs a DuckDB query (`datarecord.settle` over units × scenarios ×
  snapshots, then a NaN filter) and pulls it into polars over Arrow.

What C hands linopy at 300 × 2190 (a hook on `linopy.long._as_frame`): 69
polars frames, 22.3 M rows, 660 MB. 35 frames have a snapshot column. The
four largest are `Generator_p_min_pu`, `_p_max_pu`, `_marginal_cost` and
`_marginal_cost_quadratic`, 1 971 000 rows (900 units × 2190 snapshots), 58
MB each. Two of them are one default value in the record
(`p_min_pu = 0`, `marginal_cost_quadratic = 0`). 16 frames are empty: absent
keys whose cross product DuckDB computes and then filters away.

## Findings

1. **B saves neither time nor memory.** B builds 2.0 to 2.8 s slower than A
   at every size, and peaks 67 to 97 MB higher. Opening the record takes
   0.9 s and 77 to 87 MB, independent of size. Ran.
2. **The lazy network is read into pandas during the build.** B's peak minus
   A's grows only from 67 to 97 MB while A's loaded data grows from 3 to
   117 MB, and
   the profile shows `lazy.static` and `lazy.dynamic` under `check()` and the
   providers. Inferred from ran numbers and the profile.
3. **C is slower and heavier, and the gap grows with size.** C/A build time
   rises from 2.1 (10 × 168) to 3.9 (300 × 4380). C's build memory is 2.1
   times A's at 300 × 4380 (6.9 GB against 3.3 GB). Ran.
4. **C's cost is the long form.** linopy's spec data contract wants a
   parameter table with one column per declared dim
   (`linopy/doc/user-guide/spec-data.md`, "Parameters"), so `record.py`
   settles every key with a snapshot dim to one row per unit × snapshot,
   even a value the record stores once. The rows carry a string unit and a
   string scenario, so they are about 4 times the size of the dense float
   array linopy builds from them (660 MB of frames against 170 MB of values
   at 300 × 2190). Ran (frame sizes); the share of peak memory that the
   frames, Arrow buffers and DuckDB's own buffers each take is not measured.
5. **Density changes little.** At 100 × 1460, series and broadcast build in
   the same time on every path (within 0.2 s and 10 MB). C pays the same for
   both, because it expands static values to the same rows as series. The
   sparse ramp limits cost every path about 95 MB and 0.3 to 0.9 s, mostly
   for the 87 540 extra constraints. Absent rows save C nothing: settle
   builds the full cross product before the NaN filter, and linopy builds the
   full cube ("a sparsely filled frame costs the memory of its cube",
   `linopy/long.py:334`). Ran (numbers), read (code).
6. **Input data is not where the memory goes.** At 300 × 4380 A's network
   takes 117 MB and its build 3.3 GB. A record path can save at most the
   input data, under 4 % here. Ran. A network with many more series per
   variable (e.g. many scenarios), or one that is never all needed, could
   differ. Inferred, not tested.
7. **Fixed overhead dominates small builds.** Rendering and lowering the
   spec (`build_spec`: pyparsing, pydantic validation) takes most of A's
   2.8 s at 10 × 168 and is cached only within a process. Export (about
   3 s) and open (about 1 s) are also nearly fixed up to 15 MB records. Ran.
8. **No failures.** Every point ran 3 times on every path; the largest peak
   was 7.3 GB (C, 300 × 4380). 500 × 4380 was left out: C would need about
   12 GB by extrapolation. Ran (the rest inferred).

## Interface gaps

- **linopy:** a spec parameter table must name every declared dim. There is
  no way to pass a table without its `snapshot` column to mean "the same at
  every snapshot", though `long.py`'s pivot already broadcasts over a
  missing key column. With it, `record.py` could pass static values as one
  row per unit, which would remove the largest frames of finding 4.
- **datarecord:** `settle` only expands. It has no read that keeps a value
  stored without a dim as one row, and no read of an attribute densified
  with its default (the workaround `_default_row` in `record.py` notes this).
  The default row makes every absent key a full cross product before the
  filter.
- **PyPSA:** the spec `check()` and the providers read the lazy network
  through pandas, so a lazy open does not avoid materialising the data.
