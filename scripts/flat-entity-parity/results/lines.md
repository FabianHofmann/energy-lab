# Lines: flat route against v2

All counts come from git objects (`git show <commit>:<path>`). Nothing is read from a working tree.

## Counting rule

- A line counts if it is not blank and not a pure comment line (`#`).
- Python also drops docstring lines (module, class and function docstrings, found with `ast`). Other string literals count.
- YAML `description:` text counts. It is part of the spec.
- Tests are counted apart (`test/test_flat_entity.py`).
- Flat per feature = lines in `pypsa/optimization/flat/` at the feature commit minus at its parent. The parent is always the previous feature (linear history from 8cddf3d7 to 1f7cc5cc).
- v2 = `pypsa/optimization/` at 8cddf3d7. Each v2 YAML section goes to one feature only, so the "whole" column has no double counts (see "v2 partition").
- Engine fixes come from `git show --numstat` (raw lines, src only).

## Per feature

| Feature | flat YAML | flat Python | v2 YAML (ported part) | v2 Python (ported part) | v2 YAML (whole) | v2 Python (whole) | tests |
| --- | --- | --- | --- | --- | --- | --- | --- |
| setup (8cddf3d7, total) | 278 | 213 | – | – | 491 (rest, see below) | – | 281 |
| f01 passive branches | 105 | 108 | 155 | 63 | 368 | 230 | 77 |
| f02 storage | 136 | 7 | 273 ~ | 3 | 323 | 25 | 101 |
| f03 multiport | 40 | 53 | 68 | 108 ~ | 68 | 108 | 102 |
| f04 commitment | 239 | 34 | 225 ~ | 32 | 254 ~ | 45 | 155 |
| f05 ramping | 82 | 0 | 192 ~ | 4 ~ | 301 | 8 | 49 |
| f06 capacity | 110 | 0 | 245 ~ | 17 | 309 ~ | 43 | 110 |
| f07 global constraints | 172 | 91 | 237 ~ | 174 | 311 | 224 | 132 |
| f08 piecewise | 328 | 96 | 372 ~ | 175 ~ | 372 ~ | 175 | 314 |
| f09 maintenance | 187 | 60 | 244 ~ | 58 | 250 | 58 | 140 |
| f10 scenarios (part A) | 75 | 11 | 79 | 12 | 79 | 12 | 99 |
| **f01–f10** | **1474** | **460** | **2090** | **646** | **2635** | **928** | **1279** |
| **flat at f10 (1f7cc5cc)** | **1752** | **673** | | | | | **1560** |

`~` marks an estimate (see the last section). Flat Python per feature is all `record.py`, except f10 (+1 in `build.py`). f05 net YAML is 82: `flat.yaml` +140, `linearized_uc.yaml` −58. flat at f10: `flat.yaml` 1646, `linearized_uc.yaml` 106, `record.py` 631, `build.py` 25, `__init__.py` 17.

Ratio, ported part only: flat YAML / v2 YAML = 1474 / 2090 = 0.71. Flat Python / v2 Python = 460 / 646 = 0.71. Flat Python is mostly DuckDB that derives data the record lacks (cycles, delays, limits, maintenance windows, curve methods).

**Per-type name joins.** At 7cab2caa a parse of `flat.yaml` finds pure joins (every case `when:` is a type condition, every branch a bare name) of 78 lines, plus the `cyclic` condition 3 = **81**. That confirms the f06 note. At 4b6c832d the same parse gives 58; without `rating` (8) it gives 50, about the f01 note's 51. At 1f7cc5cc the joins are the same 81. New after f06: `curve_rating` (10, `e_nom` or `p_nom`), which is a join only if you call it one. Mixed cases that also carry a rule (`power_min_pu`, `level_rating`, `port0_sign`, `generation`, `transmission_built`) add 52 more lines that are not counted.

**Engine fixes (src only, `--numstat`, raw).** f02: datarecord `0201a99e` +4/−2. f06: linopy `96312732` +5/−4 (`model.py`; the f06 note's "8 source" is wrong). f08: mathspec `9a9ac290` +8/−6, linopy `3a6f4b53` +13/−6, datarecord `8da6aebd` +3/−2. Total +33/−20. Their tests: +116.

## v2 partition (YAML, whole column)

- f01: `passive_branch.yaml`, `line.yaml`, `transformer.yaml`, and the cycle, loss and outage parts of `system.yaml`. `transmission_expansion.yaml` goes to f07.
- f02: `storage_unit.yaml`, plus `storage.yaml` without its global-constraint (f07) and curve (f08) sections.
- f03: `multiport.yaml` without its curve sections (f08).
- f04: `commitment.yaml` without modules (110, f06), the curve (55, f08) and big-M (45, setup), plus `linearized_uc/traits/commitment.yaml` without its curve entry (~10, f08).
- f06: `capacity.yaml` without curves (f08) and tech-capacity parts (f07), plus `rating.yaml` and the commitment modules.
- f07: the GlobalConstraint and carrier-growth parts of `system.yaml`, `transmission_expansion.yaml`, `operational_limit.yaml`, and the global-constraint sections of `capacity`, `storage` and `generator`.
- f08: every curve section, `generator.yaml` (but its primary energy), `link.yaml`, `process.yaml`, and three `linearized_uc` files.
- f10: only part A (CVaR, scenario weight, `scenario_opex`). The period lines of part B (the f10 note gives 220 YAML and ~143 Python) are inside the other rows' whole.
- Not in any row: 491 YAML. This is the setup scope (`dispatch`, `oneport`, `load`, `store`, the base of `marginal_cost`, bus balance, objective, weights, commitment big-M). Also not in any row: flow-based in `system.yaml` (60), `symbols.yaml` (311). Sum: 2635 + 491 + 60 + 311 = 3497 = all v2 YAML.

## v2 machinery not tied to a feature

The flat route (`flat/*.py` at 1f7cc5cc) imports only `PiecewiseOptions` from `pypsa.optimization`. So everything else is unused on the flat route. "Partly" means that the rest serves v2 parts that were not ported.

| File (8cddf3d7) | Lines | On the flat route | Reason |
| --- | --- | --- | --- |
| `spec/naming.py` | 108 | dead | flat names are linopy names; results go to the record (`widened`) |
| `spec/render.py` | 139 | dead | no `COMPONENT`/`UNIT` placeholders; flat loads one file (`composites.py` still imports `PLACEHOLDERS`) |
| `spec/sources.py` | 386 | dead | `record.py` reads Arrow tables from `datarecord.tools.mathspec`; `active*` (15) is part of the unported f10 B |
| `spec/layers.py` | 280 | dead | one mathspec patch (`linearized_uc.yaml`); piecewise helpers (57) dead since f08; `composites.py` and `_registry.py` still import it |
| `spec/groups.py` | 170 | dead | relations and members come from the record's dimensions |
| `spec/build.py`, `__init__.py` | 88 | dead | replaced by `flat/build.py` (25) |
| `spec/checks.py` | 196 | dead (not called) | flat refuses through spec assumptions and `contract`; not checked whether every check has a counterpart |
| `spec/scaling.py` | 141 | dead (not called) | flat does not scale; whether it should is open |
| `spec/docs.py` | 420 | not a build part | renders v2 spec docs |
| `spec/symbols.yaml` | 311 | dead | v2 notation |
| `_passive_branch.py` | 227 | partly | KVL and fixed shift (63) dead (f01); losses, BODF, outages, varying shift stay |
| `_storage.py` | 25 | partly | `_retention` (3) dead; per-period, late opening, split dispatch stay |
| `_multiport.py` | 108 | dead | record holds ports as rows over `connection`; `delays()` replaces `_port_delay_source` (f03) |
| `_commitment.py` | 72 | partly | ~55 dead (f04, f05, f06, big-M since setup); `_solved_before` and the solved branch of `_p_init` (~10) stay for a rolling horizon |
| `_capacity.py` | 37 | partly | `_nom_mod`, `_nom_bound` (11) dead; activity, capital weight, first active, capital cost (20) stay for f10 B |
| `_global_constraints.py` | 224 | partly | 174 dead (f07); period helpers and carrier growth (34) stay |
| `_piecewise.py` | 75 | dead | f08 |
| `_maintenance.py` | 58 | dead | f09 |
| `_system.py` | 82 | partly | scenario weight, CVaR (12) dead (f10); labels, buses, carriers, units, weights (~42) have no flat use; period weighting, snapshot period (12) for f10 B; transmission losses (3) for f01 losses |
| `_flow_based.py` | 64 | unported | flow-based rows are not in the flat spec |
| `optimize.py` | 761 | partly | `create_model`, `spec`, `assign_solution`, `assign_duals` and their helpers (~430, estimate) are the v2 build and naming path; the accessor API (`__call__`, `solve_model`, `fix_optimal_*`) would be needed if flat became `n.optimize()` |
| `overrides.py` | 99 | dead | flat states overrides as patches or as record data (`curve_methods`) |
| `window.py` | 65 | unported | snapshot windows; rolling horizon is not ported |
| `piecewise.py` | 43 | needed | `record.py` imports `PiecewiseOptions` |
| `global_constraints.py` | 85 | unported | one user helper that adds rows to a v2 model |
| `flow_based.py` | 160 | unported | flow-based domain data |
| `abstract.py`, `mga.py` | 841 | unported | built on `n.optimize()`; not model building from the spec |

Not counted as machinery: `expressions.py` (655, statistics), `common.py` (82, cost variables for statistics), `_removed.py`, `constraints.py`, `variables.py` (101, stubs for removed v1 names).

## Engine (shared, not per feature)

| Code | Lines | Who needs it |
| --- | --- | --- |
| datarecord `src/datarecord/tools/mathspec.py` (8da6aebd) | 280 | flat only: `fragment`, `tables`, `widened` |
| PyPSA `pypsa/network/io/datarecord/` (1f7cc5cc) | 3853 | flat route reads the record; it also exists for I/O, so it is not an optimisation cost |
| linopy `linopy/spec/` (3a6f4b53) | 3329 | **both routes**: v2 `spec/build.py` also calls `Model.from_spec`. Not a flat-only cost. Which parts only flat uses (for example `given` readings) was not separated |
| mathspec | – | both routes; not counted |

datarecord `tools/pypsa.py` (2891) is not imported by the flat route.

## Estimates

- f02, f04, f05, f06, f09 "ported part" YAML: the notes' section sizes (raw lines) scaled by the file's counted/raw ratio, not counted by line range.
- f04 whole: `commitment.yaml` minus the notes' 110 + 55 + 45 raw lines. `linearized_uc` commitment curve entry ~10.
- f07 ported part: whole minus carrier growth, `counts_snapshot`, `counted_years` and the carried-over assumptions. Which period bits the flat route covers is a guess.
- f08 ported = whole: the notes list only small exclusions (signs, a cost curve inside one limit). The f08 note's 470 YAML counts `marginal_cost.yaml` and `multiport.yaml` whole. Here only their curve sections count, so this table has 372.
- v2 Python ported: f03 counts all of `_multiport.py` (the note says all dead); f05 counts half of `_p_init`; f08 includes `piecewise.py` and the three `layers` helpers.
- `optimize.py` split (~430 dead).
- Section boundaries in the v2 YAML: a section runs from its key to the next key, so shared headers (`given:`, `dimensions:`) fall to the first section or to the rest row.
