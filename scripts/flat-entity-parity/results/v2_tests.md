# v2's optimisation tests on the flat build

PyPSA `exp/flat-entity-parity` at e13b46ba. The plugin `flat_swap/plugin.py` replaces the build, solve and write-back behind `n.optimize(...)`, `n.optimize.create_model` and `n.optimize.solve_model` by `flat()` → `open_network()` → `build_model()`. No file in `repos/` changes.

**Result.** Of 304 tests that pass without the swap, 178 pass with it, but only 46 pass as they are: the record refuses integer and `now` snapshots in 194 of the 263 tests that build a model. Two failure causes are numeric, and in both the flat route is wrong: it ignores `cycles_max` and `marginal_cost_quadratic` without a refusal. No mismatch was found where v2 is wrong or where the optimum is not unique.

## What the plugin maps

- Keywords: `linearized_unit_commitment`, `piecewise_options`, `overrides` (to `flat()`); `committable_big_m`, `n.risk_preference`, `model_kwargs` (to `build_model`); `solver_name`, `solver_options`, `log_to_console`, `**kwargs` (to `m.solve`); `include_objective_constant` (v2's `_set_objective_constant` on the flat model).
- Accepted without effect: `assign_all_duals`, `cycle_basis_method`, `objective_scaling`, `meshed_thresholds`, `include_expressions` (the flat model always holds its expressions).
- `NotImplementedError("flat: …")`: a subset of snapshots, `multi_investment_periods`, `transmission_losses`, `branch_outages`, `extra_functionality`, stored overrides.
- Write-back: `power`, `store_power`, `energy`, `spill`, `status`, `start_up`, `shut_down`, the capacities, port flows from the expression `arrival`, `nodal_balance` → `marginal_price`, and global constraint duals → `mu`. Then v2's `post_processing`. `set_results` writes to the record, not the network, so the plugin maps the names itself. It writes no other duals (`mu_upper`, `mu_p_upper`, …).
- Harness options: the warning `linopy.EvolvingAPIWarning` is ignored, because v2's pytest config turns warnings into errors. With `FLAT_SWAP_DATED=1`, a network whose snapshots are not datetimes goes to the record as a copy with hourly datetimes, and the results are mapped back. This shows the cause behind the snapshot refusal. It is about 20 lines, not a one-line fix.

## Selection

- 40 files call `n.optimize` (`flat_swap/selection.txt`): 1510 tests. **Without the swap**: 1504 passed, 2 failed, 4 skipped in 30 min. The 2 failures are in `test_groups_optimization.py` (pandas 3.1 `Pandas4Warning` on `drop(inplace=…)`).
- Skipped files: `test_lopf_mga` (MGA), `test_lopf_rolling_horizon` (`window.py`), `test_flow_based` (flow-based), `test_docs` (docs), `test_statistics` (statistics only), `test_io_datarecord*` (I/O), `test_flat_entity` (the flat suite itself), `test_sclopf_scigrid` and `test_lopf_iteratively` (their own entry points), `test_optimization_spec_record` (no solve). Also skipped: `test_network`, `test_network_index`, `test_registries`, `test_options`, `test_consistency_check` and `test_temporal_clustering`, which solve only in passing.
- One flat build takes about 20 s (5 s to write the record, 15 s of DuckDB in `sources`), against about 2 s in v2. The whole selection would take several hours. So the swap ran on **15 whole files** (`flat_swap/subset.txt`), with each feature covered at least once:

| Feature | Files |
| --- | --- |
| f01 passive branches | `test_lopf_ac_dc`, `test_phase_shift_transformer` |
| f02 storage | `test_lopf_storage` |
| f03 multiport | `test_lopf_multilink`, `test_lopf_process` |
| f04, f05 commitment, ramps | `test_committable_extendable` |
| f06 capacity | `test_lopf_modularity` |
| f07 global constraints | `test_lopf_global_constraints` |
| f08 piecewise | `test_lopf_piecewise_efficiency` |
| f09 maintenance | `test_lopf_maintenance` |
| f10 scenarios | `test_riskaversion` |
| f11 groups, overrides | `test_groups_optimization` |
| general | `test_objective_constant`, `test_lopf_quadratic_costs`, `test_lopf_varying_inputs` |

Not swapped: `test_capital_cost_split`, `test_compatibility_ext_and_com`, `test_composites`, `test_lopf_and_subsequent_power_flow`, `test_lopf_basic_constraints`, `test_lopf_losses`, `test_lopf_multiinvest`, `test_lopf_piecewise_costs`, `test_lopf_unit_commitment`, `test_lopf_activity_mask`, `test_meshed_threshold`, `test_optimization_*` (5 files), `test_stochastic`, `test_storage_units_to_stores`, `test_transmission_losses`, `test_transport_delay`, `test_warnings_cyclic_storage`, `test_seasonal_line_ratings`, `test_stand_by_cost`, `test_load_shedding`, `test_pf_distributed_slack`.

## Counts (the 309 tests of the subset)

| | Tests |
| --- | --- |
| Pass without the swap | 304 (2 fail, 3 skipped) |
| Of those, build a model through the swap | 263 |
| Pass with the swap, as they are | 46 (40 of them never solve) |
| Pass with the swap and dated snapshots | 178 |
| Failures the swap adds | 126 |
| Refused for integer or `now` snapshots as they are | 194 (132 pass behind the refusal, 62 fail for a cause below) |

## Causes of the 126 added failures (with dated snapshots)

| Class | Count | Example | What would close it |
| --- | --- | --- | --- |
| The test reads v2 model names | 33 | `test_committable_extendable.py::test_big_m_formulation_constraints` | Nothing (by design), or a name map in the tests |
| An override in v2's words (v2-generated dims such as `country`, `Generator`, or `Generator_p_nom_ext`) | 21 | `test_groups_optimization.py::test_a_blank_bool_is_false` | Generate group dims and relations for an override, as v2 does (f11 Fd/Ff) |
| Refused, with another message (spec assumption against v2's error text) | 19 | `test_committable_extendable.py::test_big_m_validation` | Same refusal; align the texts or the tests' `match=` |
| Left out: investment periods | 8 | `test_groups_optimization.py::test_a_dual_over_periods_warns` | f10 part B |
| Left out: stored overrides | 6 | `test_groups_optimization.py::test_a_stored_override_fails_once_a_group_generates_its_entry_differently` | Read `n.optimize.overrides` into `flat()` |
| Left out: split Store (refused by `store_charges_with_its_net_power`) | 6 | `test_lopf_storage.py::test_store_energy_balance[store_kwargs1]` | f02 Fd |
| Left out: a subset of snapshots | 5 | `test_committable_extendable.py::test_snapshot_interval_up_down_time_calculation` | Build from a record selection |
| Left out: `active` (refused by `entity_is_active`) | 5 | `test_lopf_global_constraints.py::test_1449` | f10 part B |
| v2 refusal or warning not reproduced | 4 | `test_riskaversion.py::test_cvar_with_quadratic_opex_raises` | Port the CVaR checks; one is v2's log text for custom variables |
| **Numeric: `cycles_max` ignored** | 4 | `test_lopf_storage.py::test_cycles_max[1-False]` | Port `cycles_max`, or refuse it |
| The record refuses a solved network (`status` or `spill` stored by an earlier solve) | 3 | `test_lopf_modularity.py::test_modular_committable_with_ramp_limits` | Leave outputs out of `to_datarecord`, or check the name collision only for inputs |
| Results not written: Store `mu_upper`, `mu_p_upper` | 3 | `test_lopf_storage.py::test_store_energy_bound_dual_with_max_hours[False]` | Map `power_upper` and `energy_upper` duals |
| Harness: the warning points at the plugin, not the test | 2 | `test_objective_constant.py::test_none_warns_and_keeps_constant[optimize]` | Not a flat failure |
| Left out: `extra_functionality` | 1 | `test_groups_optimization.py::test_ccl_of_pypsa_eur` | Overrides instead |
| Left out: transmission losses | 1 | `test_lopf_ac_dc.py::test_optimize_v_ang_zero_at_slack[losses]` | f01 |
| Left out: annuity of `overnight_cost` (refused) | 1 | `test_lopf_global_constraints.py::test_transmission_cost_limit_overnight_cost` | f10 part B |
| Left out: piecewise option (refused) | 1 | `test_lopf_piecewise_efficiency.py::TestPiecewiseGeneratorEfficiency::test_piecewise_efficiency_rejects_lp_equality` | f08 Fi |
| Left out: variable phase shift | 1 | `test_phase_shift_transformer.py::TestMixedFixedAndVariable::test_mixed_solve` | f01 |
| The record refuses an unknown group label | 1 | `test_groups_optimization.py::test_group_data_fails_only_where_an_override_uses_it[unknown-label]` | Refuse only where an override reads it, as v2 does |
| **Numeric: `marginal_cost_quadratic` dropped** | 1 | `test_lopf_storage.py::test_store_results_unchanged[store_kwargs3-5400-p3]` | Add the quadratic term, or refuse it |

## Numeric mismatches

1. **`cycles_max`, 4 tests. The flat route is wrong.** A Store with `cycles_max` 1 or 3 cycles 4 times. `flat.yaml` does not name `cycles_max`, and no assumption refuses it, so the limit is dropped without a word. f02 lists it as left out (Fd), but not as refused.
2. **`marginal_cost_quadratic`, 1 test. The flat route is wrong.** The objective is 4400 against v2's 5400. The gap, 1000, is the quadratic term 0.1 · Σp² = 0.1 · 4 · 50². A one-generator check gives v2 40 and flat 20 (only the linear part). `flat.yaml` has no quadratic cost and no refusal. This also causes `test_cvar_with_quadratic_opex_raises` (v2 refuses CVaR with quadratic costs).

Not caught by a test, but the same pattern: `phase_shift_min < phase_shift_max` (a variable phase shift) is taken as the fixed `phase_shift`. 6 of the 7 `TestVariablePhaseShift` tests pass anyway, because they check only bounds and shapes. In the plugin's own checks, primals and prices differ on `storage_hvdc` and `stochastic_network` at equal objectives (degenerate LPs). No test failed on them.

## Reproduce

```bash
S=scripts/flat-entity-parity/flat_swap
uv run --with pytest-timeout pytest $(cat $S/selection.txt) -q --timeout 900 --junitxml=without.xml
FLAT_SWAP_DATED=1 FLAT_SWAP_LOG=with.jsonl PYTHONPATH=scripts/flat-entity-parity \
  uv run --with pytest-timeout pytest $(cat $S/subset.txt) -q --timeout 900 -p flat_swap.plugin
python scripts/flat-entity-parity/flat_swap/tabulate.py without.xml $S/manual.json results/v2_tests.jsonl with.jsonl
```

The per-test list is `v2_tests.jsonl`: `without`, `with`, `dated` (the record refuses the snapshots as they are), `calls` (swapped builds) and `class`. The first two files of the subset ran in an earlier pass with the same plugin. `test_keyword_overrides_flag` was rerun after a one-line harness fix (`n._model = None` before copying a solved network).
