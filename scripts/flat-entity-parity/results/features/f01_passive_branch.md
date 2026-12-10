# f01_passive_branch

Status: **partly ported.** Flows, `s_nom` bounds, `s_nom` expansion (min, max, set), KVL and fixed phase shifts match v2. No reference network runs as it is listed (Fb, Fe, Ff).

## Parity

v2 objective = `n.objective + n.objective_constant` (Fd). Dual = `nodal_balance` against `marginal_price`.

| Network | Type | Objective v2 | Objective flat | Rel. gap | Primal gap | Dual gap |
| --- | --- | --- | --- | --- | --- | --- |
| `ac_dc_meshed` (reference, stored baseline) | LP | 18441021.4777 | 1274483.1540 | 9.3e-1 | – | – |
| `ac_dc_meshed` without its CO2 limit (live) | LP | 1274483.1539937034 | 1274483.1539937032 | 1.8e-16 | 9.1e-13 | 0 |
| same, lines fixed, `s_max_pu` 0.7 (live) | LP | 1434660.0101535693 | 1434660.0101535693 | 0 | 5.7e-13 | 5.7e-14 |
| same, `s_nom_set`, `p_nom_set` (live) | LP | 1816566.1948758513 | 1816566.194875851 | 1.3e-16 | 4.5e-13 | 0 |
| `meshed_transformer` (reference) | LP | 4000.0 | refused (Ff) | – | – | – |
| `meshed_transformer`, datetime snapshot (live) | LP | 4000.0 | 4000.0 | 0 | 0 | 0 |
| `scigrid_de_4h` (reference) | LP | 1038959.8073 | refused (Fb) | – | – | – |
| scigrid, 4 h, types resolved, no StorageUnit (live) | LP | 1042988.2515021475 | 1042988.2515021602 | 1.2e-14 | 297 (not unique) | 3.8e-11 |
| same, lines extendable, `s_nom_min = s_nom` (live) | LP | 17706132.694316227 | 17706132.694316227 | 0 | 161 (not unique) | 1.6e-11 |

The scigrid optimum is not unique (the baseline says so too). The flat flows meet v2's own cycle matrix to 7e-9, and the chosen `s_nom` match to 3e-10. KVL duals are not compared: the basis differs (Fg). Tests add `meshed_sized` (`s_nom_min`, `s_nom_max`, `s_nom_set`) and `phase_shifted` (two transformers, `tap_ratio`, extendable, phase shift): objective, flows, capacities and prices match.

## Lines (`git diff --numstat 4b6c832d^..4b6c832d`, added / removed)

flat YAML +128 / −23; flat Python (`record.py`) +138 / −0; tests +98 / −5; datarecord, linopy, mathspec 0.

v2 lines this feature needs. YAML: `traits/passive_branch.yaml` 224 (flow, bounds, injection ported; losses and security not), `components/line.yaml` 23, `components/transformer.yaml` 89 (the fixed-shift KVL ported), `system.yaml` KVL about 20, `traits/transmission_expansion.yaml` 38 (not ported). Python: `_passive_branch.py` 327. Its lines 55–157 (KVL, 103 lines) are dead on the flat route, and with them `Network._cycle_matrices` and the cycle basis of `pypsa/network/graph.py`. Lines 159–327 (losses, BODF) stay.

## Model size (variables / constraints / non-zeros)

| Network | flat | v2 |
| --- | --- | --- |
| `ac_dc_meshed` without CO2 limit | 247 / 513 / 1083 | 188 / 467 / 977 |
| `meshed_transformer` | 6 / 15 / 23 | 5 / 14 / 21 |
| scigrid, 4 h, reduced | 11440 / 24720 / 45048 | 9484 / 22764 / 38084 |

The flat model has a `power` variable and a `power_set` row per Load; v2 has neither.

## Findings

- **Fa (fixed; flat spec bug since D27).** `where: p_set` is true only at a stored row, so a Load at its default `p_set` was free. Now `where: p_set < inf`. Reproducer: `three_bus()` plus `n.add("Load", "idle", bus="c")`, test `test_matches_optimize[idle_load]`.
- **Fb (record).** The record does not hold the standard line types its lines name, and their `x` is 0: `n = pypsa.examples.scigrid_de(); "line_type" in n.to_datarecord().dimensions` is `False`, with 852 typed lines. The route refuses a typed branch. The record would have to hold the type rows, or `x_pu_eff` and `r_pu_eff`.
- **Fc (record, by design).** The record holds no `x_pu_eff`, `sub_network` or cycle (`_DERIVED`, PyPSA `network/io/datarecord/schema.py:231`). `cycles()` in `record.py` derives the cycle basis and the per-unit impedance in DuckDB, without pandas: a recursive CTE `USING KEY` for the tree, one for the tree paths. The spec lists `x`, `r`, `tap_ratio`, `v_nom`, `entity_type` and `bus_carrier` under `given:`, though only the route reads them.
- **Fd (objective).** flat = `n.objective + n.objective_constant`: `capital_cost` is paid on the whole rating. A fixed entity with `capital_cost` makes a constant, which linopy refuses ("Constant values in objective function not supported"). Reproducer: `meshed_fixed()` of the tests without `lines["capital_cost"] = 0.0`.
- **Fe (other feature).** `ac_dc_meshed` has a `primary_energy` GlobalConstraint. The flat spec has none.
- **Ff (record).** `to_datarecord()` refuses the default snapshot `['now']`, which `meshed_transformer` uses.
- **Fg (basis).** The tree basis is denser than v2's `bfs-refined`: 6.1 against 4.0 entries per KVL row on scigrid. Untested alternative: a voltage angle per bus needs no basis, at one variable per bus and snapshot.
- **Fh (names).** The record names one quantity `p_nom` on a Link and `s_nom` on a Line. With no rename, six case expressions (`nominal_power`, `_min`, `_max`, `_set`, `power_max_pu`, `power_min_pu`; 51 lines) join them.
- **Fi (contract test).** `mathspec.to_spec` checks the spec alone before the merge. A drifted `p_nom_set` now fails in the expression `nominal_power_set` first, so the drift test reads `e_nom_set`.

## Left out

Transmission losses, security-constrained rows (BODF), varying phase shift and `v_ang_max` limits: no listed network needs them, and each needs more route data. Transmission expansion limits: they need GlobalConstraints. Typed branches (Fb). The T-model of a transformer with shunt admittance. `active`, periods, and a topology that differs by scenario.
