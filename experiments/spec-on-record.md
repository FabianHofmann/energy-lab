# spec-on-record

Status: answered

Issue: #15

## In short

- **The question.** PyPSA can build its optimisation model from a written
  spec. Can this build read its data from a record file, without loading
  the whole network first? Does that save time or memory?
- **Reading from a record works.** We wrote 24 test networks to records,
  opened them lazily and built each model. All 24 models are the same as
  the models built from memory. 12 networks needed a small trick, because
  the record export does not accept integer snapshots.
- **Part of the data can skip pandas.** Stored values (24 to 87 per
  network) can go from the record to linopy as DuckDB tables. Values that
  PyPSA computes still go through pandas. This needs one linopy bug fix
  (PyPSA/linopy#1224).
- **Lazy reading saves a little time, no memory.** All times start from
  the record file. Reading only what the build asks for is 0.4–0.8 s faster
  than loading the whole record into pandas first. Both use the same memory.
- **The direct path costs more.** Giving linopy DuckDB tables takes 1.2–2.6
  times as long as loading into pandas, and up to twice the memory: it
  repeats each value for every unit and hour before linopy reads it.
- **One linopy change brings it close.** If a table may leave out a
  dimension (PyPSA/linopy#1225), linopy reads only the stored rows. The
  direct path then takes 1.0–1.3 times as long as loading into pandas, and
  less memory when the values do not change over time.
- **Why the gain is small.** The input data is less than 4 % of the memory
  a build uses. The model is the cost, not the reading of the data.
- **Next.** Land the linopy fix. Discuss the linopy proposal. Let the
  record export take integer snapshots. Do not merge the direct path now.

## Question

Can PyPSA's spec build take its data from a network opened lazily from a
record, and where can it skip pandas and give linopy the record's tables
directly? Which interfaces make that possible, which are missing, and does
it save time or memory?

## How it fits together

A *record* is a network's data in a DuckDB file, written and read by the
datarecord backend of PyPSA/PyPSA#2230. A network opened lazily from a
record loads a table only when code asks for it. The *spec build* of
PyPSA/PyPSA#2128 turns the model's YAML spec into a linopy model. It asks
its *sources* for each parameter by name (a *key*). A plain key is a stored
attribute, such as `Generator_p_nom`; an `@source` key is computed by PyPSA
code. linopy takes a key as a pandas object, or as a table with one column
per dimension and one value column. Lazy reading could skip data the build
never needs. Direct tables could skip the copy into pandas.

```mermaid
flowchart LR
  mem[("network<br/>in memory")]
  file[("record<br/>DuckDB file")]
  lazy["lazy network<br/>RecordSource"]
  pd["pandas frames"]
  src["spec sources<br/>NetworkSources"]
  settle["datarecord.settle"]
  rel["DuckDB tables"]
  lin["linopy<br/>Model.from_spec"]

  mem -->|"export"| file
  file --> lazy
  lazy -->|"C: on demand"| pd
  mem -->|"A"| pd
  file -->|"B: load all"| pd
  pd --> src
  src -->|"all keys in A and C,<br/>@source keys in D and E"| lin
  file --> settle
  settle -->|"D: every unit × hour"| rel
  settle -->|"E: stored rows only"| rel
  rel -->|"plain keys in D and E"| lin

  g1{{"PyPSA: integer snapshots refused"}} -.- file
  g2{{"PyPSA: private RecordSource reads"}} -.- settle
  g3{{"datarecord: no read with defaults"}} -.- settle
  g4{{"linopy issue 1224: object index bug"}} -.- rel
  g5{{"linopy issue 1225: table may omit a dim"}} -.- rel
```

Hexagons mark the interface gaps (see [Interface gaps](#interface-gaps)).
The five builds:

| Build | What it is |
| ----- | ---------- |
| A | network generated in memory, unchanged spec build; a reference only, it reads no file |
| B | `PyPSA.build(record)`: the whole record loaded into pandas, then the unchanged build |
| C | `pypsa.Network(record)`, lazy; every key goes through pandas |
| D | C inside `direct()`: plain keys go as DuckDB tables, settled to one row per unit × snapshot |
| E | C inside `direct(expand=False)`: a key's table leaves out the dims its type does not vary along; linopy `206f3f4e` broadcasts |

## Answer

- **Yes, it reads a lazy record.** All 24 PyPSA spec test cases build a
  model equal to the in-memory build [F1]. 12 of them need a labelled
  workaround, because the backend refuses integer snapshots at export [F2].
- **It skips pandas for the plain keys.** 24 to 87 keys per case go to
  linopy as DuckDB relations, snapshot keys included, once a linopy bug is
  fixed [F5]. The rest stay on pandas for five reasons; most are `@source`
  keys that a provider derives in pandas [F4].
- **Little to gain in time or memory.** Timed from the record file (open,
  load and build), the lazy pandas path (C) is 0.4 to 0.8 s faster than
  loading the record eagerly (B), at the same peak memory [F6]. The direct
  path (D) costs 1.2 to 2.6 times B's time and 1.4 to 2.0 times its memory
  [F7]. With linopy broadcasting over the dims a table leaves out (E), it
  costs 1.0 to 1.3 times B's time, and less memory than B on static data
  [F8]. The input data is at most 4 % of the build's memory, so no read path
  can save much [F9].

Labels: *ran* = measured or tested here; *read* = from the code or docs;
*inferred* = a conclusion not tested directly.

## Branches

| Repository | Branch | Head | Why it changes |
| ---------- | ------ | ---- | -------------- |
| PyPSA | `exp/spec-on-record` | `ded77f19` | PyPSA/PyPSA#2128 merged with PyPSA/PyPSA#2230, then the direct path |
| linopy | `exp/spec-on-record` | `206f3f4e` | object-index fix, a table may leave out a dim; on `master` `bec6acf9` |
| datarecord | `main` | `c7264478` | unchanged (upstream `main` is now `aad31c0b`) |
| mathspec | `main` | `1ea31a70` | unchanged (upstream `main` is now `218b5ddc`) |

| Repository | Commit | What it does |
| ---------- | ------ | ------------ |
| PyPSA | `b4c9e9a4` | merge of `feat/mathspec-formulation` @ `9e7a7648` and `datarecord-backend` @ `ab8b65d7`, base `34509119` |
| PyPSA | `1921a488` | `pypsa/optimization/spec/record.py`: serve the plain keys off the record |
| PyPSA | `9104840f` | serve snapshot-keyed keys directly (drops the object-snapshot refusal) |
| PyPSA | `0f9191e7` | `direct(expand=False)`: a key's table leaves out the dims it does not vary along (E) |
| PyPSA | `ded77f19` | E takes those dims from its type's own flags |
| linopy | `658bed03` | match a table against an object index by its values (F5) |
| linopy | `206f3f4e` | a parameter table may leave out a dim its values are constant over |

All heads are pushed (read: `git ls-remote`). The head of PyPSA/PyPSA#2128
has moved to `e5baf9c8` since the merge. It renames `NetworkSources` to
`SpecSources`, which `record.py` uses (read).

## Merge choices

From the merge commit message of `b4c9e9a4` (read).

| File | Choice |
| ---- | ------ |
| `components/components.py` | the backend's lazy `ComponentsData` and `__deepcopy__`; the spec's `NetworkTable` keeps the dunders and the spec's bases and traits; `Components.empty` reads names without loading the static frame; `_get_data_containers` moves to `InMemorySource` |
| `components/table.py` | `NetworkTable.__setitem__` accepts the data containers, which are now properties (static, dynamic, piecewise) |
| `links.py`, `processes.py` | the spec's `_traits` and `_power_variable`; the backend's port table replaces `_unsuffixed_attrs`, which datarecord's PyPSA tool still reads [F10] |
| `io.py` → `io/` | the backend's split (`io/mixin.py`, `csv`, `excel`, `hdf5`, `netcdf`); the spec's registries I/O, boolean export cast and tag fill ported into it, and `_registries` through the datarecord schema meta, with a new test |
| `networks.py`, `transform.py`, `conftest.py`, `test_docs.py` | both sides kept |
| `pyproject.toml`, `uv.lock` | both extras; the `spec` extra's mathspec pin `cc531151` → `1ea31a70`, because datarecord `0.1.0a2` needs `mathspec>=0.5.0a1`; re-locked |

## Suites

The merge adds no failure (ran). Detail:
[`suites.md`](https://github.com/FabianHofmann/energy-lab/blob/exp/spec-on-record/experiments/spec-on-record/suites.md).

| Checkout | Commit | Passed | Failed | Errors |
| -------- | ------ | ------ | ------ | ------ |
| merge | `b4c9e9a4` | 3689 | 4 | 2 |
| spec head | `9e7a7648` | 3206 | 4 | 2 |
| backend head | `ab8b65d7` | 3238 | 1 | 2 |

The merge fails the union of the heads' failures: three `test_composites.py`
cases (pandas 3.1 deprecates `inplace=`), one scaling case that fails on all
three, and two errors for a missing `pypower`. At the heads of this branch,
linopy `test_long.py` and `test_spec_*.py` give 1056 passed, 7 skipped, and
PyPSA `test_optimization_spec_record.py` gives 40 passed (ran).

## Step 1: the lazy build

Each case is written to a record, opened lazily, and built unchanged with
the spec formulation. Detail:
[`baseline.md`](https://github.com/FabianHofmann/energy-lab/blob/exp/spec-on-record/experiments/spec-on-record/baseline.md).

- **Equal models** (F1). All 24 cases of `test/_cases.py` give the same
  model as in memory (`linopy.testing.assert_model_equal` after HiGHS, same
  objective), with the consistency check on and off. Ran.
- **Integer snapshots are refused at export** (F2). The backend's schema
  declares `snapshot` and `timestep` as `datetime`
  (`pypsa/network/io/datarecord/schema.py:642-648`), and `to_datarecord`
  raises (`tool.py:586`). datarecord itself carries `int` dims. Read.
  *Workaround (ran):* relabel integer snapshots to hourly datetimes before
  export (`baseline.py`, `relabel_snapshots`). No API relabels snapshots
  and keeps data: `set_snapshots` reindexes (read).
- **Laziness saves no reads** [F3]. In every case the build reads every
  series the record holds (one exception: `Store.p_max_pu` in
  `model_energy`, read only by a check). Ran.

| Who loads | Callers (paths in `pypsa/`) | Needs the data? |
| --------- | --------------------------- | --------------- |
| spec build | `spec/sources.py` `_numeric` and `da`, `_piecewise.py` `_breakpoint`, `calculate_dependent_values` | yes. `_numeric` asks for every numeric attribute, so most calls return empty frames (ran) |
| `consistency_check()` | `check_nans_for_component_default_attrs`, `check_time_series` | only to check it; first reader of every series when on (ran); `consistency_check=False` halves the `dynamic` calls, same series read |
| spec `check()` | `spec/checks.py` `_check_invariants`, `_has_costs` | first reader of every static frame; runs even with `consistency_check=False` (`spec/build.py:109`, read) |
| results | `optimization/common.py` `_set_dynamic_data` | no: it reads output frames the record does not hold (read) |

## Step 2: the direct path

Inside `record.direct()`, the build gives linopy a `RecordSources` wrapper.
A plain key (no `@source`) becomes one DuckDB relation: the record's rows,
settled by `datarecord.settle` over the build's units, scenarios and
snapshots, plus one row holding the schema default (*workaround*, see
datarecord gaps). Detail:
[`direct.md`](https://github.com/FabianHofmann/energy-lab/blob/exp/spec-on-record/experiments/spec-on-record/direct.md).

- The 12 cases with datetime snapshots build an equal model. The other 12
  never reach this path without the snapshot workaround (F2). Ran.
- **linopy bug** (F5). An object index of `Timestamp`s or ints fails
  against a polars or Arrow table: `_family` types it by its values, but
  `_as_polars` makes it a polars `Object` series and `_lookup` cannot cast
  the table's column to it. Fixed in `658bed03` (`infer_objects()` in both).
  The MRE
  [`mre-linopy-object-index.py`](https://github.com/FabianHofmann/energy-lab/blob/exp/spec-on-record/experiments/spec-on-record/mre-linopy-object-index.py)
  raises `InvalidOperationError` at linopy `master` `bec6acf9` and prints
  `[1. 2.]` with the fix. Ran.
- **Keys per case** (F4). Ran.

| Case | Direct | Provider | Not in record | Rewritten | Filled | No column |
| ---- | ------ | -------- | ------------- | --------- | ------ | --------- |
| ac_dc_meshed (and 4 variants) | 47 | 140 | 35 | 2 | 1 | 0 |
| storage_hvdc (and operational limit) | 71–72 | 146 | 24 | 2 | 1 | 0 |
| scigrid_de (and 2 variants) | 54 | 111–117 | 24 | 2 | 2 | 1 |
| model_energy | 87 | 124 | 15 | 2 | 0 | 0 |
| stochastic_network | 24 | 91 | 40 | 0 | 0 | 0 |

Why a key stays on pandas:

| Class | Why it cannot go direct | Basis |
| ----- | ----------------------- | ----- |
| provider | `@source`: a PyPSA provider derives it, dims included, from pandas frames. A direct form needs each provider rewritten as a query. | read |
| not in record | the component type has no members in the record, so its data lives in memory | read |
| rewritten | `calculate_dependent_values` writes it in memory before the build (Line/Link/Store `carrier`, Transformer `s_nom`); the record holds the stale value | read |
| filled | the component lacks the attribute; `NetworkSources` fills the spec's `missing` value | read |
| no column | the column is not in the record's members relation (Transformer `carrier`) | ran |
| multi-period snapshot | labels are `(period, timestep)` tuples; linopy refuses a `STRUCT` column (`TypeError`). No record case hit it | ran |

## Step 3: time and memory

Synthetic network (`synthetic.py`): N buses, 3 generators, a load and a
battery per bus. `create_model(consistency_check=False)`, no solve, fresh
process per run, minimum of 3 runs. A, B, C, D and E build equal models
(ran). Detail:
[`sweep.md`](https://github.com/FabianHofmann/energy-lab/blob/exp/spec-on-record/experiments/spec-on-record/sweep.md). It names the builds
A, A′, B, C and C2; here they are A, B, C, D and E.

Every path except A starts from the record file. Its time is open + load
(B only) + build, measured after imports; its memory is peak RSS minus RSS
after imports. Opening takes 1.0 to 1.1 s. B loads the whole record into
pandas with the public `PyPSA.build(record)` (`network/io/datarecord/tool.py:494`)
in 2.1 to 2.7 s. A, the network generated in memory, is a reference only:
it reads no file. The builds are defined in
[How it fits together](#how-it-fits-together).

Size sweep, series data (ran). Total time in s, peak memory in MB.

| Buses × snapshots | Variables | B s | C s | D s | E s | A s (ref) | B MB | C MB | D MB | E MB | A MB (ref) |
| ----------------- | --------- | ---- | --- | --- | ---- | --------- | ----- | ---- | ---- | ----- | ---------- |
| 10 × 168 | 0.01 M | 6.1 | 5.7 | 7.4 | 6.9 | 3.0 | 85 | 87 | 117 | 104 | 29 |
| 50 × 730 | 0.28 M | 6.5 | 6.1 | 8.5 | 7.5 | 3.2 | 171 | 176 | 314 | 215 | 114 |
| 100 × 1460 | 1.12 M | 7.4 | 6.6 | 9.9 | 7.7 | 3.5 | 454 | 458 | 885 | 550 | 383 |
| 300 × 2190 | 5.06 M | 9.2 | 8.7 | 20.7 | 11.4 | 5.5 | 1749 | 1742 | 3568 | 2099 | 1667 |
| 300 × 4380 | 10.11 M | 12.3 | 11.5 | 32.1 | 16.2 | 8.5 | 3355 | 3359 | 6847 | 3743 | 3271 |

Density sweep at 100 × 1460 (ran), same columns.

| Variant | B s | C s | D s | E s | A s (ref) | B MB | C MB | D MB | E MB | A MB (ref) |
| ------- | ---- | --- | --- | ---- | --------- | ----- | ---- | ---- | ----- | ---------- |
| series | 7.4 | 6.6 | 9.9 | 7.7 | 3.5 | 454 | 458 | 885 | 550 | 383 |
| broadcast (static) | 6.8 | 6.3 | 10.6 | 7.9 | 3.6 | 441 | 440 | 876 | 414 | 377 |
| sparse (`missing: absent` ramps) | 7.1 | 6.7 | 10.8 | 8.1 | 3.7 | 544 | 541 | 994 | 537 | 478 |

What linopy reads at 300 × 2190 (ran):

| Path | Frames | Rows | MB | Frames over snapshots |
| ---- | ------ | ---- | -- | --------------------- |
| D | 69 | 22 283 066 | 660 | 35 |
| E | 69 | 4 620 025 | 117 | 3 |

- **C saves a little time against B, no memory** (F6). 0.4 to 0.8 s less
  at all 7 points, within C's run-to-run spread (up to 1.5 s) but with the
  same sign every time; peaks within 7 MB (ran). B and C run the same
  readers. At 300 × 4380, B reads all 94 keys (static 1.22 s, series
  1.76 s); C reads the 37 the build asks for (static 1.32 s, mostly under
  `check()`, series 1.11 s). Most of the cost is DuckDB binding one query per
  key (B 4 472 binds, 1.6 s; C 3 445, 1.35 s), not moving data, so the load
  barely grows with the record (ran, cProfile). Starting from a record at
  all costs 3.1 to 3.9 s and 56 to 84 MB over A (ran).
- **D costs the long form** (F7). linopy's contract wants one column per
  declared dim, so D settles a value stored once to one row per unit ×
  snapshot. A string unit and scenario per row make the frames 4 times the
  float arrays linopy builds from them (660 MB against 170 MB). 60 % of D's
  build is linopy reading 69 relations; 16.7 s of it is polars pulling the
  DuckDB streams. Ran (profile, frame sizes).
- **E comes close to B** (F8). 1.0 to 1.3 times B's time (D: 1.2 to
  2.6). Memory 1.1 to 1.3 times B's on series data, and below B on static
  data (414 against 441 MB broadcast, 537 against 544 MB sparse). Ran. In
  the earlier build-only profile, the rest of E's cost is linopy's reads
  (5.9 s against 0.8 s) and the three real series (inferred).
- **Input data is not the cost** (F9). At 300 × 4380, A's network takes
  117 MB and its build 3.3 GB: under 4 %. A network with many scenarios, or
  one never fully needed, could differ (inferred, not tested).
- **Absent rows save D nothing** [F11]. `settle` builds the full cross
  product before the NaN filter, and linopy lays every parameter out on its
  cube (`linopy/long.py:334`). Ran (numbers), read (code).
- Rendering the spec (`build_spec`, pyparsing and pydantic) is about 5.8 s
  of every profiled build and is cached only within a process (ran).
- No DuckDB error in any run, duckdb 2.0.0 (ran).

## Interface gaps

Each row: where the code reaches today, and the public interface that
would replace it. `record.py` lines at `9104840f`. All read, unless marked.

**PyPSA** (most of it is the backend of PyPSA/PyPSA#2230)

| Private reach or gap | Proposed public interface |
| -------------------- | ------------------------- |
| `Components._source` (`record.py:167,301`) | `Components.source`, or `c.record` (None in memory) |
| `RecordSource._attributes(ctype)` (`record.py:312`) | `RecordSource.rows(ctype, attr) -> (relation, Flags)` and `RecordSource.members(ctype)` |
| `RecordSource._con` (`record.py:306`) | `RecordSource.connection` |
| `RecordSource._settled` plus record-wide `Flags` (E, `record.py:312` at `ded77f19`) | per-type `Flags` of the resolved rows; record-wide ones cost E 1.1 s and 0.2 GB at 300 × 4380 (ran) |
| `NetworkSources._providers`, `_component` (`record.py:159,163`) | `provided(name)`, `component(name)` on `SpecSources` |
| `NetworkSources._derived`, a wrap of `da` (`record.py:100,107`) | a read log on `SpecSources` |
| `WRITTEN`: a hand list of what `calculate_dependent_values` writes | a per-component set of attributes written since open, or export dependent values |
| plain parameters are `missing: refused` although PyPSA has a default, so the direct path densifies | `missing: <registry default>` in the spec |
| integer snapshots refused at export (F2) | let the schema's `snapshot` dim take `int` |
| `check()` and providers read the lazy network through pandas (F6) | none proposed; it pays only once input data matters (F9) |
| no one-call eager read from a path: `pypsa.Network(path)` is always lazy; materialising an opened network is private (`Components._materialize`) | `pypsa.Network(path, lazy=False)`, or a public `n.load()` |

**datarecord**

| Gap | Proposed public interface |
| --- | ------------------------- |
| no read of an attribute densified with its schema default (*workaround*: `_default_row` unions a row NULL in every dim, `record.py:339`) | `settle(rel, labels, flags, default=...)` or `Record.dense(attr, labels)` |
| `settle` builds the full cross product before dropping absent rows (F11) | settle without materialising absent cells |
| `tools/pypsa.py:1849` reads `cls._unsuffixed_attrs`, which PyPSA/PyPSA#2230 removes (F10) | use `pypsa.components.port_table`, public in PyPSA/PyPSA#2230 |

(F10) datarecord breaks against the merge: its suite gives 114 failed and
192 errors; 304 of the 306 raise `AttributeError: type object 'Links' has
no attribute '_unsuffixed_attrs'` (ran). One more failure,
`test_to_datarecord_rejects_a_cross_type_name_collision`, meets PyPSA's
unique-name `ValueError` first (ran; cause inferred: the backend's
`network/names.py`). PyPSA's own suite does not see this: the backend
vendors its own copy of the tool (`pypsa/network/io/datarecord/`, read).

**linopy**

| Gap | Proposed interface | State |
| --- | ------------------ | ----- |
| object index against a table (F5) | match by value, as `doc/user-guide/spec-data.md` "Label types" says | fixed, `658bed03` |
| a parameter table must name every declared dim; deliberate since PyPSA/linopy#1093 | a dim the values are constant over may have no column; broadcast as a read-only view | done, `206f3f4e` (F8) |
| tuple labels have no table form | accept a `STRUCT` column, or several key columns, for a dim of tuples | not tried |
| a series key with some static units expands them over snapshots | a parameter from two tables, or a null label meaning "every label" (the contract refuses it on purpose) | not tried |

**mathspec**: none found. `record.py` takes each key's dims and dtype from
the parsed spec (`spec.parameters`, `declared`) and needed nothing more
(read).

## Follow-ups

Upstream changes in landing order, with the pins each one bumps. The direct
path itself (`record.py`) is not proposed for merge: even E costs 1.0 to
1.3 times the eager pandas path (F8, F9).

1. `mathspec`: nothing.
2. `linopy`: the object-index fix, from `658bed03` (PyPSA/linopy#1224). No pin bump; the
   `spec` extra already pins mathspec `1ea31a70`.
3. `linopy`: a parameter table may leave out a constant dim, from
   `206f3f4e` (PyPSA/linopy#1225). No pin bump.
4. `datarecord`: `tools/pypsa.py` reads `pypsa.components.port_table`
   instead of `_unsuffixed_attrs` (F10). It must land with
   PyPSA/PyPSA#2230, or the tool goes to PyPSA for good (#9). No pin bump;
   the `pypsa` extra is `pypsa>=1.4`.
5. `datarecord`: a densified read with the default, and a settle that does
   not materialise absent cells. Only if the direct path is pursued.
6. `pypsa`, PyPSA/PyPSA#2230: the schema's `snapshot` and `timestep` take
   `int` (F2); public `RecordSource.rows`, `members`, `connection`, per-type
   `Flags`, `Components.source`. Bumps `datarecord==0.1.0a2` if 5 lands.
7. `pypsa`, PyPSA/PyPSA#2128: bump the `spec` extra's linopy pin `4e78d4ea`
   to a commit or release with 2 (and 3), and mathspec `cc531151` →
   `1ea31a70` as the merge does. Drop `inplace=True` in `composites.py` for
   pandas 3.1 (as in #12).
8. `pypsa`, after 6 and 7: `SpecSources.provided`, `component` and a read
   log, and `missing: <registry default>` in the spec. Only if the direct
   path is pursued.

New issues:

- PyPSA/linopy#1224, bug: a table against an object index of `Timestamp`s
  or ints fails.
- PyPSA/linopy#1225, proposal: let a spec parameter table omit a declared
  dim and broadcast.

## Against spec-on-datarecord-backend

That run (#14, closed as "not run through the official experiment
pipeline. unsure claim") made these claims.

| Claim | Here | Evidence |
| ----- | ---- | -------- |
| the spec build runs on a lazy record and gives the same model | confirmed, 24 cases (it had 12) | ran (F1) |
| merge: lazy `ComponentsData`, port table over `_unsuffixed_attrs`, registries I/O ported, `mathspec>=0.5.0a1` | confirmed; this merge made the same choices | read |
| full suite: 3 composites failures, 1 scaling failure, 2 `pypower` errors | confirmed, and none from the merge | ran |
| the lazy build costs 1–2.5 s more, about fixed per build (#14) | refuted as stated: that compared a build that reads the record with one that reads nothing. Timed from the record, lazy is 0.4 to 0.8 s faster than eager | ran (F6) |
| every static frame loads whole, mostly through `spec/checks.py` | confirmed: `_check_invariants` is the first reader | ran |
| the default consistency check reads every time series | confirmed | ran |
| `_numeric` loads frames only to test `.columns.empty` | confirmed in substance: it asks for every numeric attribute, most come back empty | ran |
| relations cost more than pandas for dense series (+1.5 s, +700 MB) | confirmed and explained: the long form (F7) | ran |
| relations could pay for sparse data | refuted for this design: absent rows save D nothing (F11) | ran |
| the peak is mostly the linopy model | confirmed (F9) | ran |
| linopy `long.py` object-index bug | confirmed, fixed, MRE (F5) | ran |
| the spec should declare `snapshot` as an `int` dim (positions), a spec break; the linopy bug then does not matter | not needed: with the linopy fix, the `str` dim stays and snapshot keys go direct | ran |
| integer positions make every build about 10 % faster | not tested | — |
| DuckDB 2.0.0 internal error on a `x IS NULL OR x = y` join | not reproduced. No run here raised it, but `datarecord.settle` avoids that join shape by design (`settle.py:159,220`), so this run cannot refute it | ran, read |
| record-aware consistency checks load a quarter of the series | not tested | — |
| the record holds no defaults; NULL means "all" | confirmed: the direct path needs the default-row workaround | read |
