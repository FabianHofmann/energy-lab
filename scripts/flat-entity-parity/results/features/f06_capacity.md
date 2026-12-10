# f06_capacity

Status: **ported.** Modular capacity of every type, `e_nom_min`/`e_nom_max`, an infinite fixed rating, and modular commitment are new; the rest was already in the flat spec and is now checked on the two reference networks. Both run with hourly datetime snapshots only (f03's Fa); nothing else is removed. Tested types for `_mod`: Generator, Link, Line, StorageUnit, Store; modular commitment: Generator, fixed and extendable. Process and Transformer read the same rows, untested.

## Inventory (before this step → now)

| Attribute | Generator, Link, Process | StorageUnit | Line, Transformer | Store |
| --- | --- | --- | --- | --- |
| nominal, `_extendable`, `_set` | ported (f00) | ported (f02) | ported (f01) | ported (f00) |
| `_min`, `_max` | ported | ported | ported (f01) | **new** (`e_nom_min`, `e_nom_max`) |
| `_mod` (integer module count) | **new** | **new** | **new** | **new** |
| infinite fixed nominal (v2 `NOM_finite`) | **new** | **new** | **new** | – |
| `p_min_pu`, `p_max_pu` / `s_max_pu` / `e_min_pu`, `e_max_pu`, static and per snapshot | ported | ported (f02) | ported (f01) | ported (f02) |
| `p_set` / `e_set` | ported | ported (f02) | – | ported |
| modular commitment | **new** | – | – | – |

## Parity

Run: `uv run python f06_capacity.py` in `scripts/flat-entity-parity`. v2 = `n.optimize(include_objective_constant=False)`; `capacity_limits` has a constant of 100 (an extendable line with `s_nom` 20), so its v2 objective is the stored one plus 100 (step 2's Fb). Primal = power of every type, capacities, module counts, levels, and status, starts and stops.

| Network | Type | Objective v2 | Objective flat | Rel. gap | Primal gap | Dual gap |
| --- | --- | --- | --- | --- | --- | --- |
| `modular` (datetime) | MILP | 258000.0 | 258000.0 | 0 | 0 | – |
| `capacity_limits` (datetime) | LP | 50595.166666666664 | 50595.166666666664 | 0 | capacities, levels 0; power 28 (not unique) | nodal 0 |
| `capacity_limits` as listed, v2 fixed to the flat solution | LP | 50495.16664794167 | – | 3.7e-10 to stored | – | – |
| `modular_sized` (test) | MILP | 10363.6 | 10363.6 | 1.8e-16 | capacities 1.4e-14; power 25 (not unique) | – |
| same, v2 fixed to the flat solution | MILP | 10363.59998986 | – | 9.8e-10 | – | – |
| `modular_commitment` (test) | MILP | 63200.0 | 63200.0 | 0 | 1.4e-14 | – |

The baseline marks `Generator-p`, `Line-s` and `Link-p` of `capacity_limits` as not unique; capacities and the Store are unique and match exactly. The "fixed" rows hold every v2 power, level, capacity and module count within 1e-7 of the flat values: v2 stays feasible at the same objective (the gap is the band). Tests (`test/test_flat_entity.py`): `modular_sized` (modular wind, Link, Line, StorageUnit and Store; `e_nom_min`/`e_nom_max`; per-snapshot `p_min_pu` and `e_max_pu`; static `e_min_pu`), `modular_commitment` (a fixed modular unit that came in on with up time left, ramp limits; an extendable modular unit with a minimum down time), `infinite_rating` (two fixed Generators with `p_nom = inf`, one with `p_max_pu` 0 in half the snapshots), and the refusal of a modular unit under the linearized commitment.

## Lines (added / removed)

PyPSA `git diff --numstat 7cab2caa^..7cab2caa`, linopy `96312732^..96312732`: flat YAML +161 / −50 (`flat.yaml` +155 / −50, `linearized_uc.yaml` +6); flat Python 0; tests +124 / −4. linopy +16 / −4 (8 source, 11 test). datarecord, mathspec 0. Workspace: `f06_capacity.py` 152.

v2 lines this feature needs. YAML: `traits/capacity.yaml` 252: the nominal parameters, `NOM_ext`, `n_mod`, `NOM_finite`, three conditions and the four rows, about 95 lines, are ported; activity, annuity and capital weight (f10), the piecewise capital cost (f08, about 100) and the global-constraint parts (f07) are not. `traits/rating.yaml` 59: ported except `available_share` (maintenance). `traits/operational_limit.yaml` 14: f07, not ported. `traits/commitment.yaml`: the module part, about 110 lines, is now ported. Python: `_capacity.py` 65: `_nom_mod` and `_nom_bound` (17 lines) are dead on the flat route (the spec reads `*_nom_mod` with its default 0, and states min and max per scenario); `_activity_mask`, `_active`, `_capital_weight`, `_first_active`, `_capital_cost` stay (f10). `_commitment.py`: `_modules_installed` (6 lines) is dead; the spec states it.

## Model size (variables / constraints / non-zeros)

| Network | flat | v2 |
| --- | --- | --- |
| `modular` | 20 / 32 / 57 | 20 / 38 / 59 |
| `capacity_limits` | 91 / 164 / 292 | 83 / 168 / 284 |
| `modular_sized` | 94 / 188 / 359 | 100 / 216 / 393 |
| `modular_commitment` | 82 / 176 / 403 | 74 / 169 / 388 |

The flat surplus is a `power` and `power_set` per Load (f01). Status, starts and stops are now integers with three rows `*_upper_modules` per committable entity and snapshot, as v2 has (Fb).

## Findings

- **Fa (names, whole `flat.yaml`).** 81 of 929 lines exist only to join the record's per-type names: `nominal_power` 8, `nominal_min` 13, `nominal_max` 11, `nominal_set` 11, `nominal_module` 11, `power_max_pu` 8, `energy_initial` 8, `energy_set` 8, condition `cyclic` 3. `power_min_pu` (15) adds 3 more for `-s_max_pu`, but also carries the StorageUnit rule. This step turned the three per-type capacity rows (`power_capacity_*`, `energy_capacity_set`) into one row each over `built` (`capacity_lower`, `capacity_upper`, `capacity_set`, `capacity_modules`), at the cost of a third case per join. mathspec offers no shorter honest form: a given parameter takes only `dims`, `dtype`, `description`. Reproducer: `mathspec.to_spec({"given": {"parameters": {"nominal_set": {"dims": ["unit"], "from": ["p_nom_set", "s_nom_set"]}}}, "dimensions": {"unit": {}}})` → "unknown key 'from' in a given parameter entry". Either a `given` alias of this kind or a record that names one quantity once (`nom`, `nom_min`, …) would delete these 81 lines.
- **Fb (mathspec, bounds).** A variable bound takes a number, a parameter or `at(parameter, by=…)`, not an expression the spec defines. Reproducer: dimension `unit`, parameter `size`, expression `limit` with case `size > 1 → size`, otherwise 1, variable `x` (integer) with `bounds: {upper: limit}` → "'limit' is not a declared parameter"; `upper: 2 * size` → "not an expression … Precompute it as a parameter". So the module count a committable entity may switch (`p_nom / p_nom_mod`, or 1) cannot bound `status`; done: three rows `status/start_up/shut_down <= modules` for every committable entity, as v2 has. Route data would have been the alternative. The non-modular case thereby lost its binary domain (the domain is one literal for the whole variable).
- **Fc (linopy, fixed in `96312732`).** `Model.type` counted variable containers, so an empty integer `module_count` made every flat model a MILP, the linearized one included (step 5's Fd). It now counts active labels, as `Model.matrices.type` already did. Reproducer: a model with one continuous `x` and a binary `z` with `mask` all False reports `MILP` from `m.type` and `LP` from `m.matrices.type`. Test `test_type_ignores_a_discrete_variable_without_active_labels`. Flat LPs now report `LP`.
- **Fd (mathspec, divisor guard).** `nominal_power / nominal_module` is refused because `s_nom_mod` (missing: 0) may make the divisor 0, though the case's `when: modular AND NOT extendable` excludes it ("guard the quotient with a where such as s_nom_mod > 0"). The guard is not traced through a named condition over an expression. Done: `modules_installed` reads `p_nom / p_nom_mod` under `when: p_nom_mod > 0`, as only committable entities read it.
- **Fe (contract test, as step 1's Fi).** The drift test of `e_nom_set` now fails in `nominal_set` first, with a `DimensionError` that does not name the parameter; it now drifts `p_dispatch_set`.
- **Ff (what is shared).** No new row names a type. A committable entity counts in `committed_rating` (one module, or the whole rating): the commitment and ramp rows read it, and `modules` (built or installed) bounds the status and the down time. Big-M rows now hold only a committable extendable entity that is not modular (`held_by_big_m`), as in v2.

## Left out

Activity and build year (`active`, `build_year`, `lifetime`), annuity and `overnight_cost`, capital weights per period: f10. Piecewise capital cost: f08. Technology capacity limits and `operational_limit` weights: f07. Maintenance (`available_share`). An infinite rating with ramp limits or on a StorageUnit's `store_power_upper` is not checked.
