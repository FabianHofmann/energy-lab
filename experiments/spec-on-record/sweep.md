# spec-on-record: does the record path save time or memory?

Question: the data starts as a record. With the spec formulation, does a
lazy build from it (B), or one that hands linopy the record's keys as
DuckDB relations (C, C2), save time or memory against reading the whole
record into pandas first and then building (A′)?

Answer: lazy reading (B) saves a little time and no memory. Timed from the
record, end to end, B is 0.4 to 0.8 s faster than A′ at every point, and
its peak memory is the same within 7 MB. The build reads most of the
record into pandas anyway; B skips only the keys the build never asks for.
C costs 1.2 to 2.6 times A′'s time and up to twice its memory. C2 costs
1.0 to 1.3 times A′'s time; its memory is 1.1 to 1.3 times A′'s on series
data and 1 to 6 % below it on static data.

Starting from a record costs about 3 to 4 s over a network that is already
in memory (A, a reference that reads no file): open 1.0 s, eager load 2.2
to 2.7 s. The load barely grows with the record (0.14 to 15 MB on disk),
so it is per-query overhead, not data volume.

This replaces an earlier sweep that timed only the model build. That sweep
compared the record paths against A, which got its data for free, and
concluded that "B costs 2.0 to 2.8 s and 67 to 97 MB more than A, so lazy
reading saves nothing". The findings say what changes.

Code: PyPSA `exp/spec-on-record` at `ded77f19`, linopy at `206f3f4e`,
datarecord at `c7264478`, mathspec at `1ea31a70`. Python 3.13.18, duckdb
2.0.0, polars 2.2.0, xarray 2026.9.0, pandas 3.1.2, numpy 2.5.5. 4 CPUs,
15 GB, nothing else running. The earlier build-only results are in
`sweep.json` at workspace commit `815d94d`.

Run:

```bash
uv run python experiments/spec-on-record/sweep.py check     # A == A' == B == C == C2 at 10 x 48, every density
uv run python experiments/spec-on-record/sweep.py sweep --work DIR   # appends to sweep.json
uv run python experiments/spec-on-record/sweep.py report    # the tables below
uv run python experiments/spec-on-record/sweep.py profile 300 4380 --out DIR --paths "A'" B
uv run python experiments/spec-on-record/sweep.py summarise DIR/profile-*.prof
uv run python experiments/spec-on-record/sweep.py handed 300 2190    # rows and MB linopy reads, C and C2
```

## Method

- **Network** (`synthetic.py`): N buses on a ring plus N/2 random chords
  (lines), N/5 DC links between random bus pairs, per bus a solar, a wind
  and a gas generator (renewables extendable), a load and an extendable
  battery storage unit. Hourly snapshots from 2030-01-01. Seed 0. PyPSA's
  tests and linopy's benchmarks hold no scalable PyPSA generator (the
  linopy benchmark `pypsa_scigrid.py` slices SciGrid-DE), so it is new.
- **Paths.** Each builds with `n.optimize.create_model(consistency_check=False)`
  and `pypsa.options.params.optimize.formulation = "spec"`, no solve.
  Every path but A starts from a record written by `n.export_to_datarecord`.
  - A′: `PyPSA.build(record)`, with `PyPSA` from
    `pypsa.network.io.datarecord` and `record` the store's one revision
    (`Workspace.process().store(path).revisions()`). `PyPSA.build` is the
    datarecord `Tool` protocol's `build`: it opens the record, then reads
    every component's static, dynamic and piecewise data into pandas
    (`tool.py:494`). Public API, no workaround. `check` asserts that no
    container is left unread.
  - B: `pypsa.Network(record)`, which opens the record lazily.
  - C: as B, inside `pypsa.optimization.spec.record.direct()`.
  - C2: as B, inside `direct(expand=False)`: each key's table leaves out
    the scenario and snapshot columns its type's rows do not vary along
    (`Record.flags(ctype=...)`, plus the dims the backend settles every
    row over), and linopy broadcasts over them.
  - A (reference only): `synthetic.network(...)` generated in memory. It
    reads no record, so it is not a record path.
- **What still runs** with `consistency_check=False`: the spec build's own
  `check()` (`optimization/spec/checks.py:228`: invariants, deprecations,
  modules, cyclic storage, energy limits, piecewise, objective) and
  `n.calculate_dependent_values()` (`spec/build.py:120`).
- **Process.** Each run is a fresh Python process. After the imports, the
  child times three parts with `time.perf_counter`:
  - *open*: B, C, C2: `pypsa.Network(record)`; A′: from the store handle
    until `PyPSA.open` returns inside `PyPSA.build` (a timing wrapper on
    the tool instance, for measurement only); A: 0.
  - *load*: A′: the rest of `PyPSA.build`, the eager read; A: generating
    the network; B, C, C2: 0.
  - *build*: `create_model`.

  *Total* = open + load + build, imports excluded. *Peak MB* = peak RSS
  (`ru_maxrss`) − RSS after imports (`/proc/self/status` VmRSS). *Load MB*
  = RSS after open and load − RSS after imports. Every child imports the
  same modules (pypsa, linopy, datarecord, duckdb, the PyPSA tool, the
  record module): 1.6 s, 314 MB.
- **Runs.** 3 per point, paths interleaved (A′, B, C, C2, A, A′, ...),
  all in one session. Every cell is the minimum over the 3 runs, per
  column, so a total can be less than the sum of its parts' minima. 23 of
  35 (point, path) pairs spread under 0.7 s in total time. The largest
  spreads are 2.9 s (C, 300 × 4380), 1.9 s (C2, 300 × 4380) and 1.5 s (B,
  10 × 168). Peak MB varies by at most 5.6 %.
- **Records** are written once per point by a separate process (`_export`,
  3.0 to 3.8 s, one run).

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

`sweep.py check` at 10 buses × 48 snapshots: A == A′, A == B, A == C and A == C2
(`linopy.testing.assert_model_equal`, before any solve) for series,
broadcast and sparse. Ran. In C, 69 keys go direct in every variant,
including `Generator_p_max_pu`, `Generator_marginal_cost`, `Load_p_set`,
`Generator_ramp_limit_up` and `_down`. 118 keys stay on pandas because
they are `@source` (121 in sparse), 21 because their component is not in the
record, 2 rewritten, 1 filled. Ran. A′ leaves no static, dynamic or
piecewise container unread. Ran. The series model solves with HiGHS
(status ok). Ran.

## Size sweep (series)

Total time from the record, s, and peak MB. A reads no record.

| buses × snapshots | variables | record MB | A′ s | B s | C s | C2 s | A s (ref) | A′ MB | B MB | C MB | C2 MB | A MB (ref) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 × 168 | 0.01 M | 0.14 | 6.1 | 5.7 | 7.4 | 6.9 | 3.0 | 85 | 87 | 117 | 104 | 29 |
| 50 × 730 | 0.28 M | 0.56 | 6.5 | 6.1 | 8.5 | 7.5 | 3.2 | 171 | 176 | 314 | 215 | 114 |
| 100 × 1460 | 1.12 M | 1.89 | 7.4 | 6.6 | 9.9 | 7.7 | 3.5 | 454 | 458 | 885 | 550 | 383 |
| 300 × 2190 | 5.06 M | 8.09 | 9.2 | 8.7 | 20.7 | 11.4 | 5.5 | 1749 | 1742 | 3568 | 2099 | 1667 |
| 300 × 4380 | 10.11 M | 14.74 | 12.3 | 11.5 | 32.1 | 16.2 | 8.5 | 3355 | 3359 | 6847 | 3743 | 3271 |

The parts, s and MB. Open is 1.0 to 1.1 s on every record path at every
point, so it is left out below. A's load is generating the network.

| buses × snapshots | A′ load | A′ build | B build | C build | C2 build | A load | A build | A′ load MB | B load MB | A load MB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 × 168 | 2.2 | 2.9 | 4.8 | 6.5 | 5.8 | 0.2 | 2.8 | 60 | 69 | 3 |
| 50 × 730 | 2.1 | 3.2 | 5.1 | 7.4 | 6.4 | 0.2 | 3.0 | 64 | 65 | 7 |
| 100 × 1460 | 2.3 | 4.0 | 5.6 | 9.0 | 6.7 | 0.2 | 3.3 | 83 | 71 | 18 |
| 300 × 2190 | 2.5 | 5.7 | 7.7 | 19.7 | 10.4 | 0.4 | 5.1 | 120 | 74 | 57 |
| 300 × 4380 | 2.7 | 8.5 | 10.5 | 31.0 | 15.2 | 0.5 | 8.1 | 157 | 79 | 117 |

C's and C2's load MB equal B's within 6 MB. `sweep.py report` prints every
part for every point and path.

## Density sweep (100 buses × 1460 snapshots)

| variant | constraints | record MB | A′ s | B s | C s | C2 s | A s (ref) | A′ MB | B MB | C MB | C2 MB | A MB (ref) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| series | 2.61 M | 1.89 | 7.4 | 6.6 | 9.9 | 7.7 | 3.5 | 454 | 458 | 885 | 550 | 383 |
| broadcast | 2.61 M | 0.15 | 6.8 | 6.3 | 10.6 | 7.9 | 3.6 | 441 | 440 | 876 | 414 | 377 |
| sparse | 2.70 M | 0.74 | 7.1 | 6.7 | 10.8 | 8.1 | 3.7 | 544 | 541 | 994 | 537 | 478 |

A′'s load is 2.2 s in every variant.

## Profiles

### From the record, end to end: A′ against B

cProfile of open, load and build, one run each, series at 300 × 4380, each
in its own process. Profiled totals: A′ 18.4 s, B 18.0 s (plain: 12.3 and
11.5). Files:
`/tmp/claude-0/-home-user/3e4805de-81f3-5012-9f25-4779ebe7ad2a/scratchpad/prof-e2e/profile-{A',B}-300x4380.prof`.

Cumulative time, s:

| step | A′ | B |
| --- | --- | --- |
| `PyPSA.open` (axes, sources; no frames) | 1.35 | 1.35 |
| `PyPSA.build` after open: `_materialize` of 9 component types | 3.13 | – |
| `lazy.static` (11 calls) | 1.22 (in the load) | 1.32 (in the build, mostly under `check()`) |
| `lazy.dynamic` | 1.76, 94 keys (in the load) | 1.11, 37 keys (in the build) |
| `create_model` | 13.6 | 16.6 |
| of which `build_spec` (spec render and lowering) | 6.4 | 6.0 |
| of which spec `check()` | under 0.3 | 1.86 |
| of which `NetworkSources.__getitem__` | 1.01 | 2.05 |
| of which linopy `_constraints` | 4.5 | 5.6 |
| duckdb `_seam.bind`, self time | 1.61 (4 472 calls) | 1.35 (3 445 calls) |

Self time by layer: datarecord+duckdb 3.5 s for A′ against 3.1 s for B;
the PyPSA record backend 0.2 s for each. The other layers match within
0.3 s.

Headline: the eager load and B's lazy reads run the same code
(`lazy.static`, `lazy.dynamic`). A′ reads all 94 dynamic keys and B the
37 the build asks for; the static tables are all read either way. Most
of the cost is DuckDB binding a query per key, not moving data: A′ binds
4 472 times and B 3 445, and the load takes 2.2 s on a 0.14 MB record and
2.7 s on a 15 MB one.

### Build only, earlier sweep

From the earlier, build-only sweep, kept for the C and C2 analysis.
cProfile, one build each (open not profiled), series at 300 × 4380 and at 10 × 168, each in its
own process. Profiled times are 1.3 to 3 times the plain ones. Files:
`/tmp/claude-0/-home-user/3e4805de-81f3-5012-9f25-4779ebe7ad2a/scratchpad/profile-{A,B,C}-{300x4380,10x168}.prof`
(the A profiles ran in one process, so the 300 × 4380 one has the spec
cached; the B and C ones do not).

Cumulative time at 300 × 4380 (s):

| step | layer | A | B | C | C2 |
| --- | --- | --- | --- | --- | --- |
| whole build | | (8.5, spec cached) | 17.6 | 39.5 | 22.6 |
| `build_spec`: render and lower the spec (pyparsing, pydantic) | pypsa / mathspec | (5.8 at 10 × 168) | 5.8 | 5.9 | 5.9 |
| `check()`, mostly `_check_invariants` | pypsa | 0.1 | 2.0 | 2.0 | 1.9 |
| `NetworkSources.__getitem__` | pypsa sources | 0.9 | 2.2 | 0.7 (pandas keys) | 0.9 (pandas keys) |
| `RecordSources.__getitem__` (build the relations) | pypsa sources | – | – | 2.5 | 1.9 (0.2 per-type flags) |
| `attach.read` (read every source) | linopy attach | 0.8 | 1.8 | 23.5 | 5.9 |
| of which `from_arrow_c_stream` (polars pulls 69 DuckDB streams, which runs their queries) | datarecord+duckdb / polars | – | – | 16.7 | 3.5 |
| of which duckdb `_seam.submit` (other query runs) | datarecord+duckdb | – | – | 5.7 | 1.6 |
| linopy `_constraints` | linopy | 5.9 | 6.7 | 15.2 (reads included) | 8.5 (reads included) |

Self time by layer, 300 × 4380:

| layer | B | C | C2 |
| --- | --- | --- | --- |
| C extensions and stdlib (pyparsing, pydantic, polars' Arrow read) | 6.6 | 21.1 | 9.4 |
| datarecord+duckdb | 2.3 | 8.5 | 3.9 |
| linopy | 3.3 | 4.0 | 3.6 |
| numpy | 1.7 | 2.1 | 2.2 |
| mathspec | 1.1 | 1.2 | 1.2 |
| xarray | 1.1 | 1.0 | 1.0 |
| pandas | 0.9 | 1.0 | 0.8 |
| pypsa | 0.4 | 0.3 | 0.3 |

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

- **C2:** the reads fall from 23.5 to 5.9 s and the Arrow pull from 16.7
  to 3.5 s. What is left is the fixed spec render (5.9 s) and linopy's
  constraint build (8.5 s with reads), as on B. The C2 profile file:
  `/tmp/claude-0/-home-user/3e4805de-81f3-5012-9f25-4779ebe7ad2a/scratchpad/prof/profile-C2-300x4380.prof`.

What linopy reads at 300 × 2190 (`sweep.py handed`, a hook on
`linopy.spec.attach._as_frame`), C against C2:

| path | frames | rows | MB | frames with a snapshot column | their rows |
| --- | --- | --- | --- | --- | --- |
| C | 69 | 22 283 066 | 660 | 35 | 22 270 110 |
| C2 | 69 | 4 620 025 | 117 | 3 | 4 599 000 |

C2's three frames over snapshots are the real series: `Generator_p_max_pu`
and `_marginal_cost` (1 971 000 rows each) and `Load_p_set` (657 000). In
`_p_max_pu`, the 300 static gas generators still take a row per snapshot
(657 000 rows): a table has one set of columns, so a series key expands
its static units. The float values linopy builds are 170 MB.

## Findings

Each finding says whether it was ran, read (in code) or inferred. **Changed**
marks a finding that differs from the earlier, build-only sweep.

1. **Lazy reading saves a little time and no memory.** From the record, end
   to end, B is 0.4 to 0.8 s faster than A′ at all 7 points, and its peak
   memory is within 7 MB of A′'s. Ran. The gap is in the range of B's
   run-to-run spread (up to 1.5 s), but it has the same sign at every
   point. **Changed:** the earlier sweep said B costs 2.0 to 2.8 s and 67
   to 97 MB more than A, so lazy reading saves nothing. That compared B's
   build, which reads the record, with A's, which reads nothing, and left
   out B's open. Against a baseline that also starts from the record, the
   cost is the record's, not laziness's, and laziness saves 0.4 to 0.8 s.
2. **Starting from a record costs 3 to 4 s and 56 to 84 MB.** A′'s total
   is 3.1 to 3.9 s above A's: open 1.0 s, eager load 2.1 to 2.7 s, and a
   build 0.1 to 0.7 s slower. B's total is 2.7 to 3.2 s and 58 to 88 MB
   above A's. Ran. Why A′'s build is slower than A's on an equal model is
   not explained. **Changed:** the earlier numbers (B 2.0 to 2.8 s above A)
   left out B's open (0.9 s).
3. **The build reads the lazy network into pandas.** B's peak equals A′'s,
   which holds the whole record in pandas before the build. The profile
   shows the same `lazy.static` and `lazy.dynamic` reads under B's build
   (`check()`, the providers) as under A′'s load. Ran (numbers, profile).
   Confirms the earlier finding 2, which was inferred.
4. **The eager load is per-query overhead.** It takes 2.1 to 2.7 s from a
   0.14 MB to a 15 MB record. DuckDB binds 4 472 queries for A′ (1.6 s self
   time) and 3 445 for B (1.35 s) at 300 × 4380. A′ reads 94 dynamic keys,
   B the 37 the build asks for, which is B's whole saving. Ran (profile);
   that binding dominates at small sizes is inferred from the flat load
   time.
5. **C is slower and heavier, and the gap grows with size.** C's total is
   1.2 (10 × 168) to 2.6 (300 × 4380) times A′'s, and its peak 1.4 to 2.0
   times A′'s (6.8 GB against 3.4 GB at 300 × 4380). Ran. **Changed** in
   size only: against A's build the earlier ratios were 2.1 to 3.9 and 2.1.
6. **C's cost is the long form.** linopy's spec data contract wants a
   parameter table with one column per declared dim
   (`linopy/doc/user-guide/spec-data.md`, "Parameters"), so `record.py`
   settles every key with a snapshot dim to one row per unit × snapshot,
   even a value the record stores once. The rows carry a string unit and a
   string scenario, so they are about 4 times the size of the dense float
   array linopy builds from them (660 MB of frames against 170 MB of values
   at 300 × 2190). Ran (frame sizes, earlier sweep); the share of peak
   memory that the frames, Arrow buffers and DuckDB's own buffers each take
   is not measured.
7. **C2 costs little more than A′, and less memory on static data.** C2's
   total is 1.0 to 1.3 times A′'s (16.2 against 12.3 s at 300 × 4380). Its
   peak is 1.1 to 1.3 times A′'s on series data (+388 MB at 300 × 4380),
   and below A′'s on static data: 414 against 441 MB (broadcast), 537
   against 544 MB (sparse). Ran. **Changed:** the earlier sweep put C2 at
   1.9 to 2.0 times A's build time and 470 MB over A. The remaining time gap
   is the reads and the fixed spec render; the remaining memory gap is the
   three series frames and their Arrow and DuckDB buffers. Inferred from
   the earlier profile and `handed`.
8. **Density changes little.** At 100 × 1460, series and broadcast differ
   by at most 0.7 s and 18 MB on A′, B and C; C2 needs 136 MB less for
   broadcast, as its static keys stay one row per unit. C pays about the
   same for both, because it expands static values to the same rows as
   series. The sparse ramp limits cost every path about 90 to 120 MB,
   mostly for the 87 540 extra constraints. Absent rows save C nothing:
   settle builds the full cross product before the NaN filter, and linopy
   builds the full cube ("a sparsely filled frame costs the memory of its
   cube", `linopy/long.py:334`). Ran (numbers), read (code).
9. **Input data is not where the memory goes.** A′'s loaded record takes
   60 to 157 MB in pandas, at most 5 % of its peak (157 of 3 355 MB at 300
   × 4380). A read path can save at most that. Ran. A network with many
   more series per variable (e.g. many scenarios), or one that is never all
   needed, could differ. Inferred, not tested.
10. **Fixed overhead dominates small builds.** At 10 × 168 the spec render
    (`build_spec`: pyparsing, pydantic validation) takes most of the 2.8 to
    2.9 s build, and the record adds a fixed 3.2 s (open and eager load),
    so A′ takes 6.1 s for a 0.14 MB record. The render is cached only
    within a process. Ran.
11. **No failures.** Every point ran 3 times on every path; the largest
    peak was 6.8 GB above imports (C, 300 × 4380). 500 × 4380 was left
    out: C would need about 12 GB by extrapolation. Ran (the rest
    inferred).
12. **Record-wide flags would have hidden half of C2's gain.** The backend's
    `RecordSource._attributes` hands each attribute's `Flags` for the whole
    record, so the generators' `p_max_pu` series kept a snapshot column on
    `StorageUnit_p_max_pu` and `_marginal_cost` (10 frames with snapshots,
    6.2 M rows, 160 MB at 300 × 2190). With `Record.flags(ctype=...)`: 3
    frames, 4.6 M rows, 117 MB, and at 300 × 4380 the build from 16.0 to
    14.9 s and 3.9 to 3.7 GB. Ran, in the earlier build-only sweep. The
    flags query takes 0.2 s in the 300 × 4380 profile.
13. **A stochastic network needs the settled dims too.** The backend settles
    a stochastic network's scenarios into every row (`RecordSource._settled`),
    while the stored rows' `Flags` say `scenario` broadcasts. Leaving
    `scenario` out then handed linopy two rows per unit, which it refused
    (`SpecDataError: parameter 'Link_p_min_pu' has more than one row for a
    coordinate`). C2 counts the settled dims as varied. Ran.

## Interface gaps

The gaps below were found before C2; C2 closes the linopy one on its
experiment branch, and needs no new datarecord option: `settle` keeps a dim
it is not given labels for as written, so C2 passes the labels of the
dims it keeps. Read (`datarecord/settle.py:40`), ran.

- **linopy:** a spec parameter table must name every declared dim. There is
  no way to pass a table without its `snapshot` column to mean "the same at
  every snapshot", though `long.py`'s pivot already broadcasts over a
  missing key column. With it, `record.py` could pass static values as one
  row per unit, which would remove the largest frames of finding 6.
- **datarecord:** `settle` only expands. It has no read that keeps a value
  stored without a dim as one row, and no read of an attribute densified
  with its default (the workaround `_default_row` in `record.py` notes this).
  The default row makes every absent key a full cross product before the
  filter.
- **PyPSA:** the spec `check()` and the providers read the lazy network
  through pandas, so a lazy open does not avoid materialising the data.
- **PyPSA (C2):** `RecordSource._attributes` returns record-wide `Flags`
  beside rows already settled over `_settled`. C2 reads
  `Record.flags(ctype=...)` (public datarecord API) and reaches into
  `RecordSource._settled`. A per-type `Flags` of the resolved rows from
  the backend would remove both. A port column (`efficiency2`) has no
  per-type flags and keeps the record-wide ones, which only overstate.
- **linopy / format:** a series key with some static units still expands
  them over snapshots, since a parameter takes one table. Avoiding it
  needs a parameter from two tables, or a null label meaning "every
  label", which linopy's contract refuses on purpose. Not tried.
- **PyPSA (eager load):** the public eager read is the datarecord tool,
  `PyPSA.build(record)` (`network/io/datarecord/tool.py:494`), which needs
  a `Record`, so a store path goes through datarecord's
  `Workspace.process().store(path).revisions()` first. `pypsa.Network(path)`
  is always lazy, and `import_from_datarecord` reads eagerly only as a side
  effect, into a network that already holds components (`network/io/mixin.py:831`).
  There is no public way to materialise an opened network
  (`Components._materialize`, `components/components.py:240`, is private).
  A′ used none of the private ones, but a `pypsa.Network(path, lazy=False)` or a
  public `n.materialize()` would make the eager read one call. Read.
