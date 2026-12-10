# f07_global_constraints

Status: **ported** for single-period models, with one part derived by the route (Fc, Fd). All five summing types of v2's `system.yaml` are stated: `primary_energy`, `operational_limit`, `transmission_volume_expansion_limit`, `transmission_expansion_cost_limit`, `tech_capacity_expansion_limit`. All three reference networks run as listed. So do `ac_dc_meshed` (f01) and `storage_hvdc` (f02); `multilink` (f03) runs with hourly datetime snapshots only (f03's Fa), CO2 limit included. I stop at `investment_period` (f10) and at `flow_based` rows; assumptions refuse both.

## Where it lives

`global_constraint` is a dimension of its own, as the record has it (I2). `global_constraint_total` is one expression with one case per type; no case names a component type twice. Three rows hold it against `constant`, one per sense (Fa). An entity is in a row's sum through one sparse parameter `global_constraint_weight` over `[scenario, global_constraint, entity]`, which `limits()` in `record.py` derives in DuckDB. The spec states the rest: a Generator counts with its power (over its `efficiency` in a `primary_energy` row), a storage entity with its withdrawal (opening less closing energy, plus inflow less spill; Stores and StorageUnits share it over `storage`), a capacity row with `built`, times `length` or `capital_cost` for a Line or a Link.

## Parity

Run: `uv run python f07_global_constraints.py` in `scripts/flat-entity-parity`. v2 = `n.optimize(include_objective_constant=False)`, which equals the stored objective plus the stored constant on every row. Primal = the variables the baseline marks unique. Dual = `mu` of each global constraint / `nodal_balance` against v2's `Bus-nodal_balance`.

| Network | Type | Objective v2 | Objective flat | Rel. gap | Primal gap (unique) | Dual gap (`mu` / nodal) |
| --- | --- | --- | --- | --- | --- | --- |
| `ac_dc_meshed_operational_limit` | LP | 1739868.6774489828 | 1739868.6774489828 | 0 | 9.1e-13 (all) | 0 / 2.3e-13 |
| `storage_hvdc_operational_limit` | LP | 2390603.927249528 | 2390603.9272495275 | 1.9e-16 | 2.0e-12 (`Generator-p`, `p_dispatch`, capacities) | 0 / 2.1e-14 |
| `ac_dc_meshed_transmission_limits` | LP | 20487856.881997637 | 20487856.881997626 | 5.5e-16 | 4.3e-12 (`Generator-p`, capacities) | 1.6e-11 / 1.5e-11 |
| `ac_dc_meshed` as listed (f01) | LP | 18441021.47772922 | 18441021.47772922 | 0 | 2.3e-12 (all) | 1.4e-12 / 2.5e-12 |
| `storage_hvdc` as listed (f02) | LP | 15881838.605836187 | 15881838.605836187 | 0 | 3.1e-12 (`Generator-p`, `p_dispatch`, capacities) | 1.1e-13 / 1.3e-12 |
| `multilink`, datetime snapshots (f03) | LP | 1916.6666666666667 | 1916.6666666666667 | 0 | not unique (25) | 1.4e-14 / 5.7e-14 |

`mu` has v2's sign. Non-unique variables (`Line-s`, `Link-p`, storage levels; on `multilink` also capacities): v2's model of each network **as listed**, with every power, level and capacity held within 1e-7 of the flat values, stays optimal at the stored objective (gaps 1e-13 to 2.6e-11; `multilink` 4.7e-9, the band). Tests: `energy_limited` (two `primary_energy` rows, one on a custom carrier attribute `ch4_emissions`; a static and a per-snapshot Generator `efficiency`; a StorageUnit with inflow and spill and a Store that is not cyclic; `operational_limit` with `>=` and with the default `==`), `expansion_limited` (carrier lists `AC, DC` and `[DC]`, Links with a `length`, a tech limit with a `bus`, one with `>=`; all four bind), and three refusals. Objective, every `mu`, capacities and generated energy match. The whole `test/test_flat_entity.py`: 53 passed (14 min).

## Lines (`git diff --numstat 0462efa6^..0462efa6`, PyPSA)

flat YAML +173 / −0; flat Python (`record.py`) +129 / −3; tests +144 / −0; datarecord, linopy, mathspec 0. Workspace: `f07_global_constraints.py` 121.

v2 lines this feature needs, about 265 YAML: `system.yaml` about 120 (parameters 22, `GlobalConstraint_energy_weight` 10, the five sums and `GlobalConstraint_total` 49, condition 9, three rows 21, assumptions 10); `traits/transmission_expansion.yaml` 38; `traits/operational_limit.yaml` 14; `traits/capacity.yaml` 10; `traits/storage.yaml` about 56 (weights, `counted_years`, opening and closing weights, `withdrawal`, two sums); `components/generator.yaml` about 25. Python: `_global_constraints.py` 309. On the flat route about 245 of them are dead: `_rows`, `_grid`, `_cells`, `_unit_grid`, `_summed`, `_extendable`, `_ones`, `_operational`, `_emissions`, `_primary`, `_tech_capacity`, `_transmission_set`, `_volume`, `_expansion_cost`, `_weight`, `_type`, `_sense`, `_constant`, `_global_constraint`. `limits()` (about 90 lines, DuckDB) replaces their membership part. The period helpers (`_periods`, `_stated`, `_counted_periods`, `_counts_snapshot`, about 45) and the carrier growth limits (20) stay for f10.

## Model size (variables / constraints / non-zeros)

| Network | flat | v2 |
| --- | --- | --- |
| `ac_dc_meshed_operational_limit` | 247 / 514 / 1113 | 187 / 468 / 1007 |
| `storage_hvdc_operational_limit` | 562 / 1088 / 2395 | 490 / 1105 / 2340 |
| `ac_dc_meshed_transmission_limits` | 247 / 517 / 1127 | 187 / 471 / 1021 |
| `ac_dc_meshed` | 247 / 514 / 1113 | 187 / 468 / 1007 |
| `storage_hvdc` | 561 / 1088 / 2415 | 489 / 1104 / 2359 |
| `multilink` | 268 / 521 / 1036 | 318 / 649 / 1144 |

Each global constraint is one row in both. The flat surplus is a `power` and a `power_set` row per Load (f01).

## Findings

- **Fa (mathspec, sense).** A row's sense cannot come from data: it is the operator in the text. Reproducer: a constraint `{dims: [limit], expression: "sum(x) sense constant"}` with a str parameter `sense` → "Cannot parse"; `{sense: sense, expression: "sum(x) <= constant"}` → "unknown key 'sense' in a constraint entry". Done: three rows `global_constraint_upper`, `_lower`, `_fix`, each with a condition on `sense`, as v2 has. They also accept `<`, `>`, `=`.
- **Fb (mathspec and record, string default).** `missing:` takes no string: `parameters: {sense: {dims: [limit], dtype: str, missing: '=='}}` → "missing is the string '=='. It takes refused, absent, or a value". The record leaves out a default row (D27), so `sense` of a default row and `carrier_attribute` of a default CO2 limit read as absent. Done: the spec's condition `equal` is "neither `<=` nor `>=`", so it restates the default `==`; `limits()` reads the default `co2_emissions` from the schema. Open: let `missing:` take a label for a str parameter.
- **Fc (mathspec, membership by label).** The spec cannot say "the entities of the carrier this row names". `when: entity_carrier == carrier_attribute` → "a relation is not a value" and "an expression reads only float and int"; `when: entity_bus == limit_bus` (two relations) → "compares relations keyed over different dimensions". It also cannot read the parameter a row names (`at(carrier_attribute, by=carrier)` is refused), and it cannot split the list `AC, DC`. The record does hold a custom carrier column (`ch4_emissions` is in its schema). Done: route data. `limits()` derives `global_constraint_weight` per (scenario, constraint, entity): the named attribute's value, or one for a named carrier, with the bus filter of a tech limit.
- **Fd (record, derived carrier).** `n.optimize()` gives a Line, Link or Store without a carrier its bus's carrier (`calculate_dependent_values`, `network/power_flow.py:835-892`), and v2's CO2 limit of `multilink` counts the Store `co2 atmosphere` only through it. The record of the network as listed holds no such carrier: `dated(NETWORKS["multilink"]()).to_datarecord().properties["entity"]` has `carrier` NULL for that Store. Done: `limits()` derives it (same family as f01's Fc).
- **Fe (reading results).** `n.buses_t.marginal_price` is not the dual of `Bus-nodal_balance` on the `storage_hvdc` networks (gap 681); the flat prices equal the model's duals to 1e-12. Compare against `n.model`, not against `marginal_price`.
- **Ff (what is shared).** Types differ by a condition (`generator`, `controllable_branch_or_line`) or the `storage` relation; `primary_energy` and `operational_limit` share `withdrawal_counted`; the three capacity types share `built`, which is zero for a fixed entity, so "extendable" needs no filter.

## Left out

`investment_period` and period weights (f10); `flow_based` rows; carrier growth limits (f10); the primary energy of a Generator with an `efficiency` curve (f08); `active`; an annuitised `capital_cost` in the cost limit (the spec reads `capital_cost` as stored). Not checked: a row whose carrier has only fixed entities (v2 builds no row; the flat row is empty), and global constraints with more than one scenario (v2 refuses the tech limit there; the flat spec does not).
