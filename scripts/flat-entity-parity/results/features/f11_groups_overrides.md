# f11_groups_overrides

Status: **ported**, with one part derived by the route (Fa, Fb). Not ported: stored overrides (`n.optimize.overrides.register`, Fe) and composite types. Whole `test/test_flat_entity.py`: 88 passed (28.5 min); 81 before this step.

**Answer.** Yes: a user group is a dimension of the record, its pointer columns are relations, its numeric columns are parameters, and an override is a `mathspec.override` patch. `flat(overrides=[...])` lays the patches over `flat.yaml` in one line; `contract` merges the result with the record's fragment, which refuses a patch that states a record entry differently. `groups.py` is dead. Two things cost something: the members of a group **with keys** are neither in the record nor statable in the spec, so `as_members` in `record.py` stages `entity.<group>` (`as_members` and `_holder`, 55 lines with docstrings, DuckDB relations, no pandas); and the user declares what a patch reads (Fc).

## Parity

Run: `uv run python f11_groups_overrides.py` in `scripts/flat-entity-parity` (`... refusals` prints Fa). v2 = `n.optimize(include_objective_constant=False, overrides=[...])`, live, baseline solver options. Networks as listed, with hourly datetime snapshots for `groups_ccl` (f03's Fa). Primal = power of Generators, Links, Lines and all capacities. Dual = the added rows / `nodal_balance`.

| Network | Type | Objective v2 | Objective flat | Rel. gap | Primal gap (power / capacity) | Dual gap |
| --- | --- | --- | --- | --- | --- | --- |
| `groups_ccl` | LP | 42200.0 | 42200.0 | 0 | 8.9e-16 / 0 | `ccl_min` 0, `ccl_max` 0, nodal 0 |
| `ac_dc_meshed_half_override` | LP | 36871453.9337466 | 36871453.9337466 | 0 | 2.3e-12 / 4.5e-12 | nodal 6.4e-12 |
| `ac_dc_meshed_full_load_hours` | LP | 19863032.597003017 | 19863032.597003017 | 0 | 4.5e-13 / 2.3e-13 | `full_load_hours` 4.5e-13, nodal 1.4e-12 |

`groups_ccl` is not unique in the baseline; it matched anyway. v2's model of each network **as listed**, with power and capacities held within 1e-7 of the flat values, stays optimal at the stored objective (gaps 3.2e-10, 4.8e-11, 2.0e-10). Tests (`test_overrides_match_optimize`, on `ac-dc-meshed` without its CO2 limit, each override changes the optimum): a group with keys, a group reached through the bus, a changed formula, a custom column; objective and capacities. `test_members_of_a_group_with_keys_are_the_ones_optimize_finds` compares `entity_ccl` with v2's `resolve`, with pandas blocked.

## What a user writes (YAML lines of the patch; the network lines are the same on both routes)

| Case | v2 | flat | Why they differ |
| --- | --- | --- | --- |
| CCL, a group with keys `country, carrier` | 7 | 15 | flat declares the dimension `ccl`, the relation `entity_ccl` and `min`, `max` under `given:` (8 lines) |
| Half override | 6 | 6 | v2 removes `Generator_ext_p_upper` and adds a row; flat adds one case to `power_max_pu` (Fd) |
| Full load hours, a custom column | 10 | 10 | both declare the parameter; flat adds `generator` to the `where:` |
| Country cap, a group without keys (test only) | 6 | 21 | flat writes the chain entity → bus → country and a Generator-only expression (Ff) |

The call: v2 `n.optimize(overrides=[p])`; flat `spec = flat(overrides=[p])`, `open_network(n, uri, spec)`, `build_model(record, spec)`.

## Lines

PyPSA `git diff --numstat 1f7cc5cc..e13b46ba` (two commits, `85243904` the v2 fix, `e13b46ba` the feature): flat YAML 0; flat Python `record.py` +82 / −4; v2 fix `optimize.py` +2 / −1; tests +215 / −7; datarecord, linopy, mathspec 0. Workspace: `f11_groups_overrides.py` 210.

v2 lines this feature needs, all Python, no YAML: `spec/groups.py` 302; in `spec/layers.py` 244 of 465 (15 functions); `optimization/overrides.py` 240; the resolver `_resolve.py` 305 and `_pointers.py` 140; group duals in `optimize.py` about 40. Dead on the flat route: all of `groups.py` (`patch`, `_parameters`, `_relations`, `_pointers`, `_dtype` ← the record's fragment and the patch; `providers`, `_rows`, `_members` ← the record's tables; `_resolved` ← `as_members`; `restated`, `_stated` ← `mathspec.merge`), and in `layers.py` `read_override`, `is_path`, `_per_call`, `_formulation`, `_used`, `group_patch`, `_stack`, `build_spec`, `check_stack`, `flatten_patch`, `update_keys`, `_flat`, `_keys`, `_repeated`, `_removals` ← `mathspec.override` in `flat()`. Lost with them: the label of a patch in an error ("the override #2") and the cache of patched specs. Group duals: `set_results` writes each added row's dual into the record under the row's name; no `mu_*` column, no `_clear_group_duals`. Not dead: `overrides.py` and `fingerprint` (stored overrides, not ported); `_resolve.py` (statistics use it).

## Model size (variables / constraints / non-zeros), flat vs v2

`groups_ccl` 77/140/236 vs 65/137/221; `ac_dc_meshed_half_override` 247/514/1113 vs 187/468/1007; `ac_dc_meshed_full_load_hours` 247/517/1146 vs 187/471/1040. Each added row has v2's count; the surplus is the Load `power` and `power_set` (f01).

## Findings

- **Fa (mathspec, members by two keys).** A sum cannot group by two relations of one key, so "the entities whose carrier and whose bus's country are the row's" is not statable. Reproducer: `uv run python f11_groups_overrides.py refusals`. `sum(x, over=entity, by=[entity_carrier[carrier], entity_bus[bus]])` → "Cannot parse"; `sum(x, by=entity_bus[bus])` (keep `entity`, add `bus`) → "does not name over="; condition `entity_carrier[carrier] == ccl_carrier[carrier]` → "compares relations keyed over different dimensions" (f07's Fc). One key loads: a chain of `sum(by=)` and `at(by=)`. Done: route data, `as_members`.
- **Fb (record, no resolved membership).** `to_datarecord()` writes a group with keys as the dimension `ccl`, the properties `ccl.country`, `ccl.carrier`, and its keys only in `schema.meta["registries"]["groups"]`. It writes no `entity.ccl`. `as_members` derives it: an entity's own key cell is its property, or its bus's where it has one port (v2: "a branch reaches a group only through one bus per port"). If the record wrote `entity.<group>`, the route would need no line. `entity_ccl` holds every one-port type; v2's `Generator_ccl` one type.
- **Fc (record, the name of a group column).** A numeric column is an attribute under its bare name: `min`, `max` over `[scenario, ccl]`, not `ccl_min`. Where two groups share a column name, both become properties: after `n.groups.add("zone", ["a"], min=[1.0])` the record of `groups_ccl` holds `ccl.min` and `zone.min` (parameters `ccl_min`, `zone_min`) and still the attribute `max`. So an unrelated group renames what a patch reads. v2 always names `<group>_<column>`. A blank cell reads as absent on both routes (the row is masked).
- **Fd (what an override can reach).** v2 overrides a row of one type (`Generator_ext_p_upper`). The flat spec has one `power_upper` for all types (D1): `null` on it would unbound every type. The override changes the formula instead, by a case with a condition on the type. `null` on an entry and a changed field work as mathspec documents.
- **Fe (stored overrides, silent before).** The record carries v2's stored patches in `meta.registries.overrides`. They name v2 entries, so the flat build ignored them. Now `contract` refuses such a record; test `test_a_record_with_stored_overrides_is_refused`. The bookkeeping (`edits`, `creates`, fingerprints of the entries a patch edits) is not ported.
- **Ff (group without keys).** Pure spec, no route code: `sum(sum(at(x, by=connection[entity]), over=connection, by=connection_bus[bus]), over=bus, by=bus_country[country])`. It counts every port of every type, so a Generator-only sum needs its own expression. Open decision: stage `entity.<group>` for these groups too (v2's length for the user, more route code).
- **Fg (v2, pandas 3.1).** `_clear_group_duals` called `DataFrame.drop(inplace=True)`, which pandas 3.1.2 deprecates; the warning is an error under pytest, so 28 tests of `test/test_groups_optimization.py` failed in the workspace environment. Fixed (`del` per column); 2 still fail on the same call inside the test file (lines 372, 389), not touched.

## Left out

Stored overrides and composite types; time-varying group columns (the record holds them as attributes over `snapshot`; not tested); a group that points to another user group; a key that differs by scenario; groups with investment periods (f10's Fa). Duals of the half override's row are not compared (not unique in the baseline).
