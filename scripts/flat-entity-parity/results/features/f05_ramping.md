# f05_ramping

Status: **ported** for ramp limits: `ramp_limit_up`, `ramp_limit_down` (static or per snapshot), `ramp_limit_start_up`, `ramp_limit_shut_down` and `p_init`, for fixed, extendable and committable Generators, Links and Processes, in the MILP and the linearized unit commitment. One pair of rows, `ramp_up_limit` and `ramp_down_limit`, covers them all; committable extendable entities take four big-M rows, as in v2. Ramp costs are left out (no reference network has one). No reference network runs as it is listed: all four have integer snapshots (f03's Fa).

## Parity

Run: `uv run python f05_ramping.py` in `scripts/flat-entity-parity`. v2 = `n.optimize(include_objective_constant=False)`; the constant is 0 on all four. Every network runs with hourly datetime snapshots and is otherwise unchanged. Primal = power, `p_nom`, and for `unit_commitment` `status`, `start_up`, `shut_down`. Dual = `nodal_balance` and the ramp rows against `*-p-ramp_limit_{up,down}`.

| Network | Type | Objective v2 | Objective flat | Rel. gap | Primal gap | Dual gap |
| --- | --- | --- | --- | --- | --- | --- |
| `ramping` | LP | 156000.0 | 156000.0 | 0 | 0 | 0 |
| `ramping_extendable_link` | LP | 114000.0 | 114000.0 | 0 | 60 (not unique); `p_nom` 0 | 0 |
| `ramping_extendable_link` as listed, v2 fixed to the flat power | LP | 113999.99999150001 | – | 7.5e-11 | – | – |
| `process_ramp` | LP | 250.0 | 250.0 | 0 | 0 | 0 |
| `unit_commitment` (re-check of step 4, with the ramps of `coal`) | MILP | 762500.0 | 762500.0 | 0 | 0 | – |

All v2 objectives equal the stored ones. The baseline marks `ramping_extendable_link` as not unique in primal and dual; the duals match all the same. The ramp row count matches v2 on each network (22+22, 44+44, 2+2, 5+5). Tests in `test/test_flat_entity.py` (44 pass, 10 min): `test_ramp_limits_match_optimize` (`ramped`: a fixed Generator with per-snapshot `ramp_limit_up` and a `p_init`, an extendable Generator, a fixed Link with `p_init`, an extendable Link, a Link with only `ramp_limit_shut_down`, a Process with only `ramp_limit_down` and `ramp_limit_start_up`; objective, power, row count, ramp duals); `test_unit_commitment_matches_optimize` now also on `commitment_ramped` and `commitment_ramped_extendable` (a committable extendable unit that came in off, so the big-M rows bind); the linearized test no longer removes v2's ramp rows.

## Lines (`git diff --numstat abeb80a0^..abeb80a0`, added / removed)

flat YAML +143 / −63 (`flat.yaml` +141 / −1, `linearized_uc.yaml` +2 / −62); flat Python 0; tests +63 / −6; datarecord, linopy, mathspec 0. Workspace: `f05_ramping.py` 100.

v2 lines this feature needs. YAML: `traits/ramping.yaml` 313: the limits, about 200 lines (parameters 30, `previous_p`, `p_carried_over`, four rates and two allowances 76, three conditions 14, six rows 80), are ported; the ramp costs, about 85 lines (two parameters, the `ramp_up` variable, `ramp_down`, `ramp_down_brought_in`, `ramp_opex`, `ramp_priced`, the cost row, two assumptions), are not. Python: `_p_init` in `_commitment.py`, 12 lines: its first-window branch is dead on the flat route (the spec states `initial_power`); its solved branch serves a rolling horizon. `_status_initial` was dead since f04.

## Model size (variables / constraints / non-zeros)

| Network | flat | v2 |
| --- | --- | --- |
| `ramping` | 36 / 116 / 184 | 24 / 104 / 160 |
| `ramping_extendable_link` | 74 / 244 / 438 | 62 / 234 / 416 |
| `process_ramp` | 9 / 25 / 35 | 6 / 22 / 29 |
| `unit_commitment` | 60 / 100 / 253 | 54 / 130 / 277 |

The flat surplus is the `power` and `power_set` of each Load (f01); the ramp rows are as many as v2's.

## Findings

- **Fa (what is shared).** One formula covers every type and every kind of unit: `power - previous_power <= ramp_up_rate * rating_on_before + start_up_rate * (rating_on - rating_on_before)`, and its mirror for the fall. `rating_on` is `p_nom × status` for a committable entity and `power_rating` (so `power_capacity` where extendable) otherwise; for the latter `rating_on = rating_on_before`, and the row reduces to `ramp_up_rate * power_rating`. v2 needs two allowance cases per direction for the same thing. A committable extendable entity cannot use it, as `power_capacity × status` is bilinear: it has the four big-M rows of v2 (`ramp_*_limit_*_big_m`, over `committable`). No row names a component type: Stores, Loads, StorageUnits and branches have no ramp attributes, so the record holds no rows for them.
- **Fb (split with f04, done).** The four rates and `previous_power` moved from `linearized_uc.yaml` into `flat.yaml`. The patch now holds only the relaxed domains, `tightened` and the four tightening rows; `tightened_from_previous` reads the new condition `previous_power_known`. `previous_power` is now two single-case expressions (`initial_power`: zero where a committable entity came in off, else `p_init`; then `previous_power`), which also avoids Fc.
- **Fc (mathspec, disjoint cases).** Cases `when: C` and `when: NOT C` are refused when the named condition `C` compares expressions ("cases 'a' and 'b' cannot be told apart before the data arrives"). Hit through the member-form test, where `has_status` becomes `sum(...) > 0`. Reproducer, passed to `mathspec.to_spec`: dimensions `unit`, `group`; relation `group_unit: {key: group, values: unit}`; parameter `size: {dims: [unit]}`; condition `grouped: sum(at(size, by=group_unit[unit]) * 0 + 1, over=group, by=group_unit[unit]) > 0`; expression `y` with cases `a: {when: grouped}`, `b: {when: NOT grouped}` → `SchemaError`. With `grouped: size > 0` it loads. `C` and `NOT C` are disjoint whatever the data. Not fixed; avoided by the spec shape of Fb. The new condition `has_status` names `entity_committable` once, so the member form rewrites one condition instead of `bounded`.
- **Fd (linopy, model type).** Every flat model reports `m.type == "MILP"` since f04, even with no committable entity: `status`, `start_up`, `shut_down` exist with size 0, and `Model.type` counts variable containers (`len(self.binaries)`, `linopy/model.py:1872`). Reproducer: build `ramping` with `flat()`: `m.type` is `MILP`, `m.variables["status"].size` is 0. HiGHS still solves it as an LP and returns duals, so the comparisons above use them; the type column above is v2's. Not fixed.
- **Fe (record).** Integer snapshots on all four networks (f03's Fa); the live variants relabel them as hourly datetimes.

## Left out

Ramp costs (`ramp_up_cost`, `ramp_down_cost`): the `ramp_up` variable, the cost row and the objective term; no reference network has one. Period starts (`position(snapshot, within=period)`, f10). `active` and late opening (`opening_late`). A power solved in an earlier window (rolling horizon). Modular committable units (f06): `NOM_committed` is one module there, here `p_nom`.
