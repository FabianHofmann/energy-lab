# spec-on-record-fast: can the direct DuckDB path beat pandas?

Question: `spec-on-record` found the direct DuckDB path (D, E) slower than
pandas (B, C). Was it only implemented badly? With a careful
implementation, does it beat lazy pandas (C) and eager pandas (B) in time
and peak memory?

Answer:

- **Time: a tie with C, a small win over B.** The best variant (H) is
  within 0.3 s of C at every point (10.8 against 11.0 s at 300 × 4380)
  and 0.1 to 0.8 s faster than B from 50 buses on. The run-to-run spread
  is larger than the gap to C.
- **Memory: yes, on series data.** H peaks 8 % below B and C at
  300 × 4380 (3081 against 3364 MB). On static data the gain is 6 %, but E and
  F have it too, so the dense layout does not cause it. On sparse data
  the gain is 3 %.
- **The old path was wasteful, the colleagues are right about that.** E
  spent 5.6 s on 69 keys that pandas reads in 1.1 s. The new path reads
  them in 0.9 s.
- **The floor is the rest of the build.** 90 % of C's time is not the
  read of the plain keys: open, spec render, the checks' static frames,
  the provider keys and linopy. A read that cost nothing would save 1.1 s
  of 11.8 s.

Labels: *ran* = measured or tested here; *read* = from the code;
*inferred* = a conclusion not tested directly.

Code: PyPSA `exp/spec-on-record-fast` at `5c86655`, linopy at `206f3f4`
(unchanged), datarecord at `c726447` (unchanged), mathspec at `1ea31a7`.
Python 3.13.18, duckdb 2.0.0, polars 2.2.0, pandas 3.1.2, numpy 2.5.5,
xarray 2026.9.0. 4 CPUs, 15 GB, one timing job at a time.

Run:

```bash
uv run python experiments/spec-on-record-fast/sweep.py check          # A == B ... H at 10 x 48, every density
uv run python experiments/spec-on-record-fast/sweep.py sweep --work DIR   # appends to sweep.json
uv run python experiments/spec-on-record-fast/sweep.py report
uv run python experiments/spec-on-record-fast/sweep.py budget STORE --paths C E F G H
```

The harness imports the old one (`experiments/spec-on-record/sweep.py`)
and reuses its child, sweep, report and profile. Only the paths differ.

## Paths

Named as `experiments/spec-on-record.md` names them. The old harness's
names are in brackets.

| Path | What it is |
| ---- | ---------- |
| A (A) | network in memory, reads no file. Reference only. |
| B (A′) | whole record read into pandas, then the build |
| C (B) | lazy network, every key through pandas |
| D (C) | C inside `direct()`: plain keys as relations, one row per unit × snapshot |
| E (C2) | `direct(expand=False)`: a table leaves out the dims it does not vary along |
| F | E with `default="grid"`: lean SQL, still a labelled relation for linopy |
| G | `direct(expand=False, dense=True)`: DuckDB places rows by position, numpy lays them out, linopy gets an array |
| H | G with `probe=True`: the objective check asks the record, not pandas |

A to E are unchanged and run on the same commits as F to H.

## Method

The protocol of the old sweep (ran): a fresh process per run, 3 runs per
point, paths interleaved, each cell the minimum. Time = open + load +
build after the imports. Memory = peak RSS − RSS after the imports.
`create_model(consistency_check=False)`, spec formulation, no solve.

Equality (ran): `sweep.py check` builds A to H at 10 × 48 for series,
broadcast and sparse. Every model equals A's
(`linopy.testing.assert_model_equal`). In G and H all 69 direct keys take
the new route; none falls back to the relation. An independent review
repeated this at 300 × 4380: G and H equal A, 69 of 69 keys as arrays
(ran). The PyPSA unit test asserts only that some key takes the new
route, so a partial fallback would pass it.

## Where the time went before: C against E

Wall clock per step at 300 × 4380, series, one instrumented run each
(`sweep.py budget`, file `budget-series-300x4380.json`). A step's time
excludes the steps nested in it. Ran.

| Step | C | E | F | G | H |
| ---- | - | - | - | - | - |
| open | 1.07 | 1.10 | 1.17 | 1.10 | 0.95 |
| `check()` without its reads | 0.26 | 0.26 | 0.24 | 0.25 | 0.22 |
| spec render (`build_spec`) | 2.24 | 2.31 | 2.13 | 2.16 | 2.07 |
| `lazy.static`, 11 frames into pandas | 1.07 | 1.09 | 1.12 | 1.06 | 0.93 |
| `lazy.dynamic`, series into pandas | 0.96 (37 keys) | 0.31 (3) | 0.27 (3) | 0.29 (3) | 0.02 (2) |
| `NetworkSources` keys, the rest | 0.63 (234 keys) | 0.48 (165) | 0.44 (165) | 0.43 (165) | 0.43 (165) |
| direct: refusal | – | 0.05 | 0.05 | 0.05 | 0.05 |
| direct: build the query (G, H: build, run, fetch and lay out) | – | 0.79 | 0.51 | 0.82 | 0.81 |
| direct: run the query, Arrow to polars | – | 3.75 | 1.09 | – | – |
| direct: linopy table ingest and grid | – | 0.98 | 0.82 | – | – |
| linopy `from_spec`, the rest | 5.37 | 5.95 | 5.80 | 5.48 | 4.98 |
| other | 0.21 | 0.20 | 0.18 | 0.20 | 0.18 |
| total | 11.81 | 17.27 | 13.84 | 11.85 | 10.64 |

The instrumented totals are 0.6 to 2 s above the plain ones, and one run
varies by about 0.5 s. Read the rows, not the last digit. The budget is
one run per path, and C's key cost is counted differently from G's (C's
includes its `lazy.dynamic` reads). Differences below 0.5 s between
columns are not established.

- **The 69 plain keys** cost C 1.14 s (its `lazy.dynamic` and
  `NetworkSources` rows less H's). They cost E 5.57 s, F 2.47 s, G 0.87 s
  and H 0.86 s. Ran.
- **E's query time is execution, not transfer.** DuckDB runs the 69
  queries in 3.17 s; polars takes the Arrow result in 0.14 s. Three
  series keys take 2.60 s of it, the 66 small keys 0.57 s. Ran
  (`fetch_arrow_table` then `pl.DataFrame`, per key).
- **Why a series key was slow.** `EXPLAIN ANALYZE` of
  `Generator_marginal_cost` (1.03 s): the default row, NULL in every dim,
  joins to all 3.9 M coordinates, so `settle` runs a window over 7.9 M
  rows to drop it again. The same rows joined to their positions take
  0.06 s. Ran.

## What was tried

Effect at 300 × 4380, series. "Sweep" = the final sweep, minimum of 3.

| # | Change | Effect | Kept |
| - | ------ | ------ | ---- |
| 1 | Default by a join onto the label grid; `settle` gets the stored rows with their own flags, so no window over the default row (F) | sweep: E 15.2 → F 11.9 s; 3729 → 3807 MB. Query run 3.75 → 1.09 s. Ran | yes, as F |
| 2 | A key without a default builds no grid (part of F) | not measured alone | yes |
| 3 | DuckDB joins each row to the positions of its labels and returns integers; `fetchnumpy`; numpy scatters into the array, the default first, then rows by how many dims they name (G) | one series key: 1.16 s query + ingest → 0.09 s fetch + 0.07 s layout. Ran | yes |
| 4 | One query per component type for all its static keys, one members read per type (G) | 66 small queries, 0.57 s to run → 4 batches 0.07 s + the member reads 0.04 s. Ran | yes |
| 5 | The dims a key varies along come from the fetched rows, not from a per-type `Flags` query (G) | not measured alone (old report: 0.2 s) | yes |
| 3–5 | G as a whole | sweep: E 15.2 → G 10.9 s; 3729 → 3098 MB. Ran | yes |
| 6 | The objective check asks the record whether a cost is non-zero, and no longer reads `Generator.marginal_cost` into pandas a second time (H) | budget: `lazy.dynamic` 0.29 → 0.02 s. Sweep: 10.9 → 10.8 s, 3098 → 3081 MB, inside the spread. Ran | yes, as H |
| 7 | Scatter by flat position in the layout | 0.16 → 0.14 s for three series. Ran | yes, in the noise |
| 8 | DuckDB `threads` 1 / 2 / 4 for the positions query | 0.17 / 0.10 / 0.06 s; 4 is the default. Ran | no change needed |
| 9 | `preserve_insertion_order=false` | 0.068 against 0.061 s. Ran | dropped |
| 10 | Fetch form for 3.9 M rows: labelled rows to numpy 0.55 s, to Arrow 0.07 s; positions to numpy 0.06 s | strings into numpy objects are the cost; positions avoid them. Ran | positions + numpy |
| 11 | One scan per attribute for all types (7 scans return no row, 0.2 s) | not done: the backend's relations are per type. Inferred gain ≤ 0.2 s | – |
| 12 | A positional table form in linopy | not done: linopy's dense `DataArray` input already is the positional form (G). Read | – |
| 13 | Prepared statements | not done. The connection is already one per record. Read | – |

Changes that would speed up every path equally were left out: caching
the spec render (2.2 s), a faster `lazy.static` (1.1 s), a faster open
(1.0 s).

## Size sweep (series)

Total time from the record in s, and peak MB. Ran.

| buses × snapshots | variables | B s | C s | D s | E s | F s | G s | H s | A s (ref) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 × 168 | 0.01 M | 5.5 | 5.4 | 6.7 | 6.2 | 5.8 | 5.8 | 5.5 | 3.0 |
| 50 × 730 | 0.28 M | 5.9 | 5.6 | 7.6 | 6.4 | 5.9 | 5.4 | 5.4 | 2.9 |
| 100 × 1460 | 1.12 M | 6.2 | 6.0 | 9.5 | 7.2 | 6.5 | 6.0 | 6.0 | 3.5 |
| 300 × 2190 | 5.06 M | 8.5 | 8.0 | 18.3 | 10.2 | 9.2 | 8.0 | 7.8 | 5.4 |
| 300 × 4380 | 10.11 M | 11.6 | 11.0 | 30.4 | 15.2 | 11.9 | 10.9 | 10.8 | 8.3 |

| buses × snapshots | B MB | C MB | D MB | E MB | F MB | G MB | H MB | A MB (ref) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 10 × 168 | 85 | 87 | 118 | 107 | 103 | 91 | 92 | 30 |
| 50 × 730 | 176 | 175 | 319 | 222 | 211 | 176 | 176 | 114 |
| 100 × 1460 | 456 | 462 | 882 | 546 | 543 | 430 | 428 | 383 |
| 300 × 2190 | 1749 | 1754 | 3594 | 2084 | 1984 | 1609 | 1601 | 1668 |
| 300 × 4380 | 3363 | 3364 | 6883 | 3729 | 3807 | 3098 | 3081 | 3272 |

Spread of the 3 runs in total time: above 0.7 s in half of the 56 cells,
up to 2.1 s (F, 300 × 4380: 11.9, 14.0, 12.5 s) and 3.2 s for D. Peak MB
varies by up to 6 %. At 300 × 4380 the memory ranges of G and H
(3081 to 3119 MB) and of C (3364 to 3395 MB) do not overlap.
`sweep.py report` prints open, load and build for every point and path.

## Density sweep (100 buses × 1460 snapshots)

| variant | B s | C s | D s | E s | F s | G s | H s | A s (ref) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| series | 6.2 | 6.0 | 9.5 | 7.2 | 6.5 | 6.0 | 6.0 | 3.5 |
| broadcast | 6.7 | 6.2 | 10.2 | 7.2 | 6.7 | 6.0 | 6.2 | 3.3 |
| sparse | 6.7 | 6.4 | 10.5 | 7.7 | 7.1 | 6.4 | 6.5 | 3.6 |

| variant | B MB | C MB | D MB | E MB | F MB | G MB | H MB | A MB (ref) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| series | 456 | 462 | 882 | 546 | 543 | 430 | 428 | 383 |
| broadcast | 444 | 443 | 888 | 413 | 410 | 417 | 415 | 378 |
| sparse | 546 | 537 | 990 | 536 | 522 | 516 | 519 | 478 |

## Findings

1. **[F1] The direct path now ties lazy pandas in time.** G and H are
   within 0.3 s of C at every size from 50 buses, and 0.1 to 0.4 s slower
   at 10 × 168. The spread of a cell is 0.2 to 2.1 s, so the sign of the
   gap is not established. Ran.
2. **[F2] It beats eager pandas by a little.** H is 0.1 to 0.8 s faster
   than B at every point but 10 × 168, where they tie. C already was. Ran.
3. **[F3] It needs less memory on series data.** G and H peak 7 to 8 %
   below B and C at 300 buses (−266 and −283 MB at 300 × 4380). At 100 × 1460: −7 % for series, −6 % for broadcast, −3 % for sparse.
   At 50 buses and below there is no gain. Ran. Cause, inferred: C keeps
   the series twice, as the lazy network's pandas frames and as the
   arrays linopy reads; G keeps only the arrays. The shares are not
   measured.
4. **[F4] E lost to its SQL, then to the table form.** E → F removes the
   window over the default row: −3.3 s. F → G removes the labelled long
   table: −1.0 s and −700 MB. In F, DuckDB still writes a string label
   per row (1.09 s for the queries) and linopy matches the strings to
   positions (0.82 s). Ran.
5. **[F5] linopy needs no new input form.** G hands a `DataArray` over
   the dims the rows name, broadcast to the declared dims as a view,
   which is what the pandas path hands too. linopy and datarecord are
   unchanged. Ran.
6. **[F6] The floor: 90 % of the build is not the read.** In C's budget,
   10.7 of 11.8 s are open (1.1), spec render (2.2), the static frames
   the checks and providers read through pandas (1.1), the provider keys
   (0.4), `check()` (0.3) and linopy (5.4). The 69 plain keys take 1.1 s
   in C and 0.9 s in H. A direct read that cost nothing would make the
   build 10 % faster than C. Ran (budget), inferred (the bound).
7. **[F7] What limits the direct read itself.** Of H's 0.86 s: about
   0.2 s are three series scans (near the cost of decoding the parquet
   and one hash join), 0.2 s are 7 scans for types that hold few or no rows
   of a series attribute, 0.14 s the numpy layout, and the rest builds the
   plans of 19 queries. Ran (per-query timings).
8. **[F8] Small models pay a fixed cost.** At 10 × 168, G is 0.4 s and H
   0.1 s behind C. The direct path plans its queries whatever the size.
   Ran.
9. **[F9] The static frames are still read twice.** `check()` and the
   providers load all 11 static frames into pandas (1.1 s). G reads the
   static keys again from DuckDB (0.1 s). Only a record-aware `check()`
   and providers written as queries would remove the pandas read. Not
   tried. Read.

## Interface changes

Only PyPSA changed. All of it is experimental code of this branch.

| Package | Where | Change | Why |
| ------- | ----- | ------ | --- |
| PyPSA | `optimization/spec/record.py:143` | `direct(dense=False, default="row", probe=False)` | selects F, G, H; the defaults keep D and E as they were |
| PyPSA | `record.py:110-116` | `Reads.dense`, `.default`, `.probe`, `.fetched` | the options, and the log of keys handed as arrays |
| PyPSA | `record.py:365` `_dense`, `:421` `_statics`, `:459` `_series`, `:478` `_member_columns` | a key as an array; one query per type | G |
| PyPSA | `record.py:618` `_placed`, `:726` `_laid` | rows → positions in DuckDB; positions → array by the broadcast rule in numpy | G; `_placed` knows nothing of PyPSA and fits datarecord |
| PyPSA | `record.py:687` `_on_grid` | default by a left join onto the label grid | F |
| PyPSA | `record.py:646` `nonzero(c, attr, names, sns)` | answers "any non-zero value?" off the record, or None | H |
| PyPSA | `optimization/spec/checks.py:250` `check(..., probe=None)`, `:205`, `:232`; `build.py:121` | the objective check takes a probe | H; without it the check reads a series into pandas that the build reads again |
| linopy | – | none | the dense `DataArray` input is enough (F5) |
| datarecord | – | none | `settle` is used as it is, with true flags in F |

Proposals that follow, none implemented upstream:

- **datarecord:** a read that places rows, `place(rel, labels, flags)` →
  positions in place of labels, 0 for "every label". It is `_placed`.
  With it a consumer needs neither `settle` nor the default-row
  workaround.
- **PyPSA backend (PyPSA/PyPSA#2230):** a public form of
  `RecordSource._attributes`, `._con` and `._settled`, which G still
  reaches into, and one relation per attribute over all types, which
  would save the empty scans (F7).
- **PyPSA spec build:** record-aware checks. `probe` is one hook for one
  check.
- **linopy:** nothing. PyPSA/linopy#1225 (a table may leave out a dim)
  is not needed by G.

## Tests

- PyPSA `test_optimization_spec.py`, `test_optimization_spec_equivalence.py`,
  `test_optimization_spec_record.py`: 257 passed, 1 xfailed at `5c86655`.
  Ran. `test_optimization_spec_record.py` had 40 tests, all passing, at
  the branch start `ded77f1` (ran); it now has 77: the 12 record cases
  also build with `default="grid"`, `dense=True` and `probe=True`, and
  one test compares the probe with pandas. The other two files were not
  run at the branch start.
- linopy and datarecord: no line changed, so their suites were not run.

## Not tried

- One scan per series attribute for all types (F7).
- Providers and `check()` as queries, which is the only way past the
  floor on the read side (F9).
- Multi-period snapshots and `int` or `str` parameters in G: they fall
  back to the relation path. No sweep network has them.
- Stochastic networks in the sweep. The 12 PyPSA record cases include
  one and pass in every mode (ran), but its time and memory are not
  measured.
- Networks larger than 300 × 4380.
