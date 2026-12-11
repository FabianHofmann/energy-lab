# cold-start

Status: answered

Issue: none (the question came from a chat; open one if it needs tracking)

## In short

- **The question.** Opening a network from a record and building its model
  cost about 7–8 s in a fresh process, for small and large records alike.
  How much of that can go, without an on-disk cache?
- **About 40 %.** scigrid_de: 8.2 → 4.9 s. ac_dc_meshed: 7.8 → 5.0 s.
- **Model build: 4.3 → 1.6 s.** mathspec PR 1045 gives 1.7 s of it. Two
  PyPSA fixes give the rest: `types()` no longer builds a query to test a
  key, and traits are no longer loaded once per component.
- **Load: 2.4 → 1.9 s.** The largest cost was one join per attribute in a
  chained query, which was not on the list of suspects. Note: the fix for
  it (`de429c0`) was reverted in PyPSA/PyPSA#2250, which costs about 0.5 s
  of that gain. See [After the merge](#after-the-merge).
- **Import: 1.5 s, untouched.** It is now the largest single phase.

## Question

Where does the fixed cost of `pypsa.Network(record)` and
`n.optimize.create_model()` go in a fresh process, and how much of it can
be removed without caching anything on disk?

## Branches

| Repository | Branch | Head | Why it changes |
| ---------- | ------ | ---- | -------------- |
| PyPSA | `exp/cold-start` | PyPSA/PyPSA#2244 | the fixes, on `v2` @ `49be419` |
| mathspec | `exp/cold-start` | `05263d3` | head of energy-models/mathspec#1045 |
| datarecord | `exp/cold-start` | one commit on `c726447` | imports `NAME` from `mathspec._grammar`, which PR 1045 needs |
| linopy | `exp/cold-start` | `4e78d4e` | unchanged, the pin of `v2` |

The workspace `pyproject.toml` overrides `v2`'s git pins of linopy and
mathspec, so the editable checkouts win.

## Result

Protocol: fresh process per run, minimum of 7 interleaved runs per
combination, no solve. Times from `experiments/cold-start/bench.py`:
import, open with all static frames read, `create_model()`. Raw runs:
`experiments/cold-start/ab.jsonl`, script: `ab.sh`. Each column is its own
minimum, so `total` is not the sum.

| Record | Combination | import | load | model | total |
| ------ | ----------- | -----: | ---: | ----: | ----: |
| scigrid_de | `v2` | 1.49 | 2.41 | 4.25 | 8.19 |
| scigrid_de | + PR 1045 | 1.51 | 2.39 | 2.59 | 6.68 |
| scigrid_de | head | 1.44 | 1.86 | 1.60 | 4.90 |
| ac_dc_meshed | `v2` | 1.56 | 2.29 | 3.47 | 7.76 |
| ac_dc_meshed | + PR 1045 | 1.43 | 2.23 | 2.15 | 5.80 |
| ac_dc_meshed | head | 1.45 | 1.90 | 1.49 | 4.97 |

The PyPSA commits, each measured on its own while the work ran (machine
noise about ±0.2 s):

| Commit | What | Gain |
| ------ | ---- | ---- |
| `de429c0` | a type's static values join in one SQL statement, not one join per attribute (951 of 2176 binds); reverted in PyPSA/PyPSA#2250 | load −0.3 to −0.4 s |
| `4711226` | member metadata read once per open; `types()` tests `dim in record.properties` instead of building a relation (108 calls per model) | model −0.5 to −0.7 s, load −0.2 s |
| `aab403d` | no curve probe for a record without breakpoints | ≈ 0 here, 170 binds fewer at open |
| `22487b6` | a type's ports read once when deriving the registry schema | small |
| `469f459` | whole-record flags read once per open | load −0.1 s |
| `e0ae40d` | traits renamed as text, not loaded twice each (86 lowerings per build) | spec build 0.9 → 0.45 s |

Tests: `pytest repos/PyPSA/test -k "datarecord or spec or optim"`: 1016
passed, 113 skipped, 12 xfailed on the head. The two pypower comparisons
were left out: `pypower` is not installed.

The suspects named at the start:

| Suspect | Held? |
| ------- | ----- |
| `flags()` runs 7 times | Partly. The cost is the one-time owner map, which resolution needs. The repeated whole-record call is gone; the 5 per-type calls need a grouped query in datarecord. |
| Metadata read repeatedly | Yes. Fixed in `4711226`. |
| Checks (`_verify`, `_unheld`) cost 0.3 s | Mostly no. That time is the first `_registry` build, which the open needs anyway. |
| `curve_columns` plans every Link attribute | Yes, but about 170 binds, not 420 plans. Fixed in `aab403d`. |
| Facts in the manifest | Not built. Estimate: about 0.2 s, at the cost of a format change. |

Where the head still spends time, in a fresh process:

- import of pypsa: 1.5 s, not studied.
- load: static frames, about 0.8 s, which is real work; datarecord,
  mathspec and pydantic imports, 0.35 s; `_registry`, 0.25 s, mostly an
  empty `pypsa.Network()`; the owner map and axes, 0.4 s.
- model: spec build 0.45–0.55 s; linopy assembly about 0.5 s, spread over
  xarray constructors; reading data from the record about 0.35 s; GC about
  0.2 s.

## After the merge

PyPSA/PyPSA#2250 reverted `de429c0`. The review of #2244 found that
hand-written SQL does not compose with the rest of the datarecord backend,
and that its `_scratch` helper copied `datarecord.duck.scratch_table`.
Without it, opening scigrid_de takes about 0.5 s longer (load 2.01 → 2.49 s,
minimum of 5 fresh-process runs, on a slower machine than the tables above).

The cost itself stays open. After any change to DuckDB's tables,
duckdb-python binds every step of a relation's query again, at 10–20 ms per
step. A long chain of joins pays this many times. Two fixes are possible:
datarecord's templating layer, or an opt-out in duckdb-python that accepts
an out-of-date `rel.columns` until the query runs.

## Follow-ups

Upstream PRs in landing order:

1. `mathspec`: merge energy-models/mathspec#1045.
2. `datarecord`: take `NAME` from `mathspec._grammar` (branch
   `exp/cold-start`), with #1045. Still a private name, so #2 stays open.
3. `pypsa`: PyPSA/PyPSA#2244, merged into `v2` (`a2d76d6`). Still to do: bump the `mathspec` pin to
   the merge of #1045.

Open decisions:

- the rebind cost of chained relations: a templating layer in datarecord,
  or an opt-out proposed to duckdb-python.

- a grouped `flags` query in datarecord (about 0.15 s, more with many types);
  new public API.
- `_registry` without an empty `pypsa.Network()` (about 0.15 s).
- `gc.freeze()` after import in the calling script (about 0.2 s); a process
  setting, so not for the library.
- pre-built Lark tables (30–45 ms); not worth the coupling to Lark's version.
- the 1.5 s import of pypsa: the next target.
- `test_a_trait_is_a_spec_of_its_own` renames both sides as text, so it would
  miss a placeholder in a label or case name, which `mathspec.rename` keeps.
  Compare against `mathspec.rename` plus descriptions only. The lasting fix:
  `mathspec.rename` without loading twice, so PyPSA can call it again.
