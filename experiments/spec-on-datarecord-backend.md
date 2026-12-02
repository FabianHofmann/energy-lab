# spec-on-datarecord-backend

Status: superseded by [spec-on-record](spec-on-record.md). Its section
"Against spec-on-datarecord-backend" checks each claim below.

## Question

Can the spec build of PyPSA PR 2128 run on a network opened lazily from a
datarecord record (the backend branch), and does handing the record's data
to linopy as DuckDB relations, instead of through pandas, save time or
memory?

## Branches

| Repository | Branch | Commit | Why it changes |
| ---------- | ------ | ------ | -------------- |
| PyPSA | `exp/spec-on-datarecord-backend` | `94e5f3e9` | PR 2128 (`2c2ed6f8`) merged with the backend (`lkstrp/datarecord-backend`, `3d44bba9`), the relation reader, integer snapshots, fixes for the merge |
| linopy | `master` | `bec6acf` | unchanged |
| mathspec | `main` | `1ea31a7` | unchanged |
| datarecord | `main` | `c726447` | unchanged |

The measurements below ran in PyPSA's own environment, with linopy
`4e78d4e` (the pin of PR 2128), mathspec `0.5.0a1` and datarecord `0.1.0a2`.
The tests also pass in this workspace at the commits above.

The PyPSA commits on top of the merge `eaa7429f`:

| Commit | What it does |
| ------ | ------------ |
| `13f85a94`, `45705d58` | the reader `pypsa/optimization/spec/record_direct.py` and its test `test/test_spec_record_direct.py` |
| `3ebeff5e`, `39d93eba` | snapshots as positions, relations only for stored series, equality-join settling, record-aware consistency checks |
| `7778d9b1` | `snapshot` as an `int` dim in the spec (`system.yaml` and 10 traits); `NetworkSources.snapshots` is a `RangeIndex` |
| `49dc1223` | the registries I/O and composite tag fill of PR 2128, which the merge lost |
| `94e5f3e9` | `NetworkTable._static_names`, so a table without a lazy store has a length |

## Result

The answer: yes, the build runs on a lazily opened record and gives the same
model. Relations do not pay for dense time series: pandas arrays are the
cheaper carrier. Two side results do pay: integer snapshot positions make
every build about 10 % faster, and consistency checks that query the record
load a quarter of the time series.

### The merge

| File | Choice |
| ---- | ------ |
| `network/io/mixin.py` | the backend's file; PR 2128's registries I/O ported back afterwards (`49dc1223`), also into the datarecord schema meta |
| `components/components.py` | the backend's lazy `ComponentsData` and `__deepcopy__`; its dunders that `NetworkTable` has, and `_get_data_containers`, dropped; PR 2128's `_as_xarray("active")` kept; `ComponentsData` before `NetworkTable` in the bases |
| `components/table.py` | `__len__`, `empty`, `__repr__`, `__setitem__` load no data |
| `links.py`, `processes.py` | `_unsuffixed_attrs` dropped; `_port_suffix` comes from the backend's `port_table` |
| `transform.py`, `networks.py`, `conftest.py`, `test_docs.py`, `pyproject.toml` | both sides kept; `mathspec>=0.5.0a1` |

PyPSA full suite on `94e5f3e9`, PyPSA's own environment: 3744 passed,
1 failed, 565 skipped, 2 xfailed. The failure,
`test_optimization_scaling.py::test_scaling_policy[multi_period-create-kwargs6]`,
fails on `2c2ed6f8` too.

| Run (workspace environment) | Result |
| --------------------------- | ------ |
| PyPSA `test_spec_record_direct.py` | 38 passed |
| PyPSA `test_registries.py` | 80 passed, 16 skipped |
| PyPSA `test_optimization_spec_equivalence.py`, `test_optimization_formulation.py` | 33 passed, 1 xfailed |
| PyPSA `test_io_datarecord*.py` | 375 passed, 59 skipped |
| linopy `test/test_spec_*.py` | 757 passed, 7 skipped |
| PyPSA full suite | 3717 passed, 4 failed, 459 skipped, 2 xfailed, 2 errors |

- Three failures are in `test_composites.py`: `pypsa/composites.py:432`
  passes `inplace=True`, which pandas 3.1 deprecates. The workspace has
  pandas 3.1.2, PyPSA's lock 3.0.5; with 3.0.5 the file passes. The line
  comes from PR 2128, and spec-build already proposes the fix.
- The fourth is the scaling failure above.
- The two errors are a missing `pypower` in the workspace environment.
- The workspace collects fewer tests: `test_docs.py` finds no `docs/` from
  the workspace root, and `sklearn` is missing.

### Unchanged spec build on a lazy network

`test/test_spec_record_direct.py` runs 12 cases (AC/DC, stochastic,
multi-period, storage, SciGRID, unit commitment, model.energy). For each, it
writes the network to a record, opens it lazily and builds the model. Every
case gives the same variables, constraints and objective as the in-memory
build.

- The lazy build costs 1–2.5 s more on these small cases. The cause is not
  profiled.
- Every component type's static frame loads whole, mostly through
  `spec/checks.py` (`if col in c.static`).
- The default consistency check reads every time series. `_numeric` in
  `spec/sources.py` loads frames only to test `.columns.empty`.

### Relations instead of pandas

`direct_reads()` in `record_direct.py` hands each plain key with stored
series rows to linopy as a DuckDB relation: one row per cell, with dims
named after the spec. Static values stay pandas broadcasts. Every `@source`
is unchanged.

Large case: 300 buses, 900 generators, 2190 snapshots, consistency check
off, each build in a fresh process, minimum of 3 runs, all on one machine.
Every build gives the same model.

| Build | String snapshot labels: s / peak MB | Integer positions: s / peak MB |
| ----- | ----------------------------------- | ------------------------------ |
| in memory | 4.40 / 1090 | 3.86 / 1096 |
| lazy, pandas | 5.65 / 1157 | 5.09 / 1128 |
| lazy, 17 keys as relations | 7.03 / 2019 | 6.57 / 1822 |

Run: `uv run python experiments/spec-on-datarecord-backend/big_bench.py run 300 2190`
from the workspace root. The string column is commit `39d93eba`, the integer
column `94e5f3e9`.

- Relations cost +1.5 s and +700 MB against the lazy pandas build. A dense
  series as a long table carries a unit, a scenario and a snapshot label per
  value, needs a DuckDB ranking query to settle NULL (meaning "all") rows,
  and linopy turns it back into arrays. Pandas skips all three.
- The peak of every pandas build is mostly the linopy model, not the data.
- Relations could pay for sparse data (`missing: absent` parameters with
  few rows) or data that does not fit in memory. Neither was measured.

### Integer snapshot positions

The spec declares `snapshot` as `int`, and the build numbers snapshots
`0…T-1`. `relabel()` gives the model the network's labels back.

- Every build is about 0.5 s faster, the in-memory build too (table above).
- Labels, parameters, solution and objective are the same as before.
- Multi-period builds take the same path: `snapshot_period` maps integers to
  integers, and the record's `STRUCT(period, timestep)` is joined to
  positions once.
- It breaks the spec as an interface: an override that declares
  `snapshot: {dtype: str}` raises `LanguageError`.
- Linopy reports errors with positions (`snapshot=0`), not timestamps.

### Record-aware consistency checks

`record_direct.py` runs four checks of `pypsa/consistency.py` as DuckDB
queries on the record. On the large case with the check on, the build loads
12 time series instead of 43, at about 0.1 s. Their messages match the
pandas checks on a network with planted faults and on a clean one.

### What the record holds

- A NULL scenario or snapshot means "all"; snapshots are never expanded.
  Attributes that do not vary by scenario have no scenario column.
- Rows are not limited to their type: Generator `p_nom` also holds the
  Links' rows (`filter=False`).
- Defaults are not stored. A NaN cell is a row with a NULL value.
- Multi-period snapshots are `STRUCT(period, timestep)`. A round trip turns
  `datetime64[ns]` into `[us]`.
- Per-port values such as `efficiency2` are their own attribute; bus ports
  are columns of the static relation.
- `x_pu_eff` and the other dependent values have rows only if
  `calculate_dependent_values()` ran before export.
- The unit filter (active in any scenario, bus exists) runs as a join without
  loading a static frame.

### Issues found

- linopy `long.py` `_family` / `_as_polars`: an object index of timestamps or
  ints becomes a polars Object series, and the join fails.
- DuckDB 2.0.0: a join on `x IS NULL OR x = y` over about 657k rows raises an
  internal error that invalidates the database. Two equality joins plus
  `UNION ALL` avoid it. Not yet reported upstream.

## Landing plan

1. `linopy`: turn an object index of timestamps or ints into a typed polars
   series in `long.py`. Not needed once snapshots are integers; worth fixing
   on its own.
2. `pypsa`, PR 2128: `snapshot` as an `int` dim (`7778d9b1`), with
   `docs/contributing/formulation.md` and a release note for the spec break.
3. `pypsa`, backend branch: the merge fixes (`49dc1223`, `94e5f3e9`), public
   series flags per attribute so the build can skip empty frames, and
   `datetime64[ns]` kept through a round trip.
4. `pypsa`, after 2 and 3: record-aware consistency checks in
   `pypsa/consistency.py`, and `_numeric` asks the store instead of loading
   a frame.
5. DuckDB: an upstream issue for the internal error.

Not proposed: relations for dense series, and the reader module. The
remaining time cost to look at next is the lazy overhead of about 1.2 s on
the large case.
