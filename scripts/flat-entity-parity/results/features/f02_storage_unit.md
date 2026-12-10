# f02_storage_unit

Status: **ported**, with one difference in the objective (Fb). StorageUnits match v2 on both reference networks: dispatch, store, state of charge, inflow, spill, standing loss, both efficiencies, cyclic and initial level, `max_hours`, extendable `p_nom`, `state_of_charge_set`, `p_dispatch_set`, `p_store_set`. `storage_hvdc` runs only without its CO2 limit (Fe). Per-period cycling is left out because the flat spec has no periods yet (f10).

## Parity

Dual = `nodal_balance` against `Bus-nodal_balance`, and `energy_balance` against `StorageUnit-energy_balance` with the sign flipped, because v2 writes the balance as `… == soc`.

| Network | Type | Objective v2 | Objective flat | Rel. gap | Primal gap (unique vars) | Dual gap |
| --- | --- | --- | --- | --- | --- | --- |
| `model_energy_240h` (reference, stored baseline) | LP | 6088729141.034209 | 6088729141.034209 | 0 | 0 | not unique in v2 |
| `storage_hvdc` (reference, stored baseline) | LP | 14670508.8254 | 2079498.2499 (no CO2 limit) | 8.6e-1 | – | – |
| `storage_hvdc` without its GlobalConstraint (live, `include_objective_constant=False`) | LP | 2079498.2498676633 | 2079498.2498676633 | 0 | 4.5e-13 | 1.4e-14 / 2.7e-15 |
| same, default `n.optimize()` (`m.objective.value`) | LP | 868168.4694 | 2079498.2499 | 1.4 | – | – |

Unique variables, from the baseline and from v2's own re-solves. On `model_energy_240h`: everything except `Generator-p`, which has the wind/solar tie. On `storage_hvdc`: `Generator-p`, `StorageUnit-p_dispatch`, `StorageUnit-spill` and all capacities. On the unique variables the largest gap is 0 and 4.5e-13. `p_store`, `state_of_charge`, `Link-p` and `Line-s` are not unique in v2 itself. On `storage_hvdc` the two duals match even though v2 flags its storage duals as not unique, because both models take the same solver path. Tests: `storage_units` (inflow and spill, standing loss, `state_of_charge_set`, a fixed unit with a capital cost, an extendable cyclic unit), `storage_scheduled` (adds `p_dispatch_set` and `p_store_set`; its levels are unique) and `storage_hvdc` without its GlobalConstraint. Each test compares the objective, dispatch, spill, capacities and prices, and the levels where they are unique.

## Lines (added / removed)

PyPSA `git diff --numstat b8340674^..b8340674`, datarecord `0201a99e^..0201a99e`:
flat YAML +184 / −47; flat Python (`record.py`) +16 / −5; tests +120 / −5 (PyPSA) and +10 / −0 (datarecord); datarecord source +4 / −2; linopy and mathspec 0.

v2 lines this feature needs. YAML: `components/storage_unit.yaml` 136, all of it ported. `traits/storage.yaml` 332: the level, `p_store`, spill, `level_before`, `level_carried_in`, storage opex, `LEVEL_set` and the `p_store` lower bound, about 150 lines, are ported. Global-constraint withdrawal, periods, the piecewise cost and the assumptions are not. Python: `_storage.py` 47. On the flat route its `_retention` becomes dead (the spec computes `(1 - standing_loss) ** snapshot_weighting_stores`). `_per_period`, `_inactive_snapshots`, `_opens_late` and `Store_split_dispatch` still serve parts that are not ported.

## Model size (variables / constraints)

| Network | flat | v2 |
| --- | --- | --- |
| `model_energy_240h` | 2646 / 5280 | 2646 / 5766 |
| `storage_hvdc` without GlobalConstraint | 561 / 1087 | 489 / 1103 |

The flat model carries the `store_power` and `spill` lower bounds and the `spill` upper bound as variable bounds. It also has a `power` per Load (see f01).

## Findings

- **Fa (datarecord, fixed in `0201a99e`).** The record keeps a row whose value is NULL wherever a time series has a gap, and `tables` passed these rows on. linopy then refused the parameter ("carries 22 row(s) with no value"). Reproducer: `r = pypsa.examples.storage_hvdc().to_datarecord(); r.attributes["state_of_charge_set"].aggregate("count(*), count(value)").fetchall()` gives `[(24, 2)]`. `_rows` now drops such rows after `settle`, as `_set` already did for properties. Test: `test_tables_leave_out_a_row_without_a_value`.
- **Fb (objective; settles step 1's Fd).** v2's spec pays capital cost only on chosen capacity (`NOM_ext * capital_cost`, `traits/capacity.yaml:140`). The flat spec now does the same in `built`, so a fixed entity costs nothing and puts no constant into the objective. The refusal that step 1 recorded as Fd is gone, and `meshed_fixed` keeps its line `capital_cost`. `n.optimize()` then subtracts `capital_cost × nom` of extendable units outside the spec, through a fixed variable `objective_constant` (`optimize.py:247`). So flat = `m.objective.value + n.objective_constant` = `n.optimize(include_objective_constant=False)`. Where the constant is 0 (`model_energy_240h` and every f00 network), flat = `m.objective.value` exactly. The flat spec cannot subtract the constant, because linopy refuses any constant in an objective. Reproducer: `linopy.Model.from_spec(mathspec.to_spec({"parameters": {"p_nom": {"dims": ["unit"]}, "capital_cost": {"dims": ["unit"]}}, "dimensions": {"unit": {}}, "variables": {"capacity": {"dims": ["unit"], "bounds": {"lower": "p_nom"}}}, "objective": {"sense": "minimize", "expression": "sum(capital_cost * (capacity - p_nom))"}}), data)`, where `data` holds one unit `a` with `p_nom` 2 and `capital_cost` 3 as Arrow tables, raises "Constant values in objective function not supported." Doing what v2 does (a fixed variable) is the forbidden trick. Tests now run v2 with `include_objective_constant=False` and compare against `n.objective`. Open decision: accept this, or let linopy carry an objective constant.
- **Fc (names).** The record names the level attributes per type: `state_of_charge_initial`/`e_initial`, `cyclic_state_of_charge`/`e_cyclic`, `state_of_charge_set`/`e_set`. Two case expressions and one condition join them (`energy_initial`, `energy_set`, `cyclic`; 22 lines). This is the same pattern as step 1's Fh.
- **Fd (what is shared).** One `energy_balance`, `energy_upper`, `energy_lower` and `energy_set` covers Stores and StorageUnits over the subset dimension `storage` (I2). They differ by data: `store_power` exists only for StorageUnits, and the level rating is `max_hours × power rating` for a StorageUnit and `e_nom` for a Store. Two things are not shared. First, a StorageUnit's `power` is its dispatch, as v2's `POWER` placeholder says, while a Store's `power` is its net power. A new expression `net_power` (power less `store_power`) feeds the bus balance and `p_set`. Second, a StorageUnit's `p_min_pu` bounds `store_power`, not `power` (a case in `power_min_pu`). A Store that v2 splits (efficiency ≠ 1, `marginal_cost_store` or `marginal_cost_dispatch`) needs `store_power` too. It is not ported and is refused by the assumption `store_charges_with_its_net_power` (`test_a_store_with_an_efficiency_is_refused`). PyPSA now deprecates StorageUnit in favour of exactly such Stores, so porting the split would serve both types.
- **Fe (other feature).** `storage_hvdc` has a `primary_energy` GlobalConstraint (f07). The reduced variant removes it and nothing else.

## Left out

Per-period cycling and initial level (`*_per_period`): there are no periods yet (f10). `active` and late opening. Store split dispatch and `cycles_max` (Fd). Storage withdrawal in global constraints (f07). Piecewise marginal cost (f08). `p_nom_mod` (f06). The extra rows v2 adds for an infinite `p_nom` (`NOM_finite`).
