# spec-on-record, step 1: baseline

Issue #15. Workspace branch `exp/spec-on-record`; PyPSA `exp/spec-on-record` at `b4c9e9a4`.
Harness: `baseline.py`. Line numbers refer to the committed sources at those revisions. Raw data: `baseline.json` (consistency check on), `baseline-nocheck.json` (off).

**Result (ran).** All 24 cases of `repos/PyPSA/test/_cases.py` build the same linopy model
from a lazily opened record as from the in-memory network, in both modes
(`linopy.testing.assert_model_equal` after HiGHS; objectives identical). 12 cases (marked `*`)
need the snapshot workaround below. The lazy build reads every series the record holds in
every case, so laziness saves no series reads in this suite. What `--no-check` saves is only
calls that return empty frames.

## Integer snapshots: interface gap and workaround

- **Gap (read).** The PyPSA backend refuses integer snapshots at export:
  `repos/PyPSA/pypsa/network/io/datarecord/tool.py:586` (in `to_datarecord`, `tool.py:513`)
  raises when the snapshot axis, or the `timestep` level of a multi-period network, is not
  datetime. The cause is the backend's schema: it declares the `snapshot` and `timestep`
  dimensions as `dtype="datetime"` (`repos/PyPSA/pypsa/network/io/datarecord/schema.py:642-648`;
  datarecord's copy in `repos/datarecord/src/datarecord/tools/pypsa.py:2538-2544`).
  datarecord itself carries integer dimensions: `repos/datarecord/src/datarecord/schema/dtypes.py:20`
  maps `int`, and the same backend schema declares `period` as `dtype="int"` (`schema.py:650-651`). So the refusal is a choice of the
  PyPSA backend's schema, not a limit of datarecord.
- **No relabel API (read).** Neither PyPSA nor datarecord relabels snapshots while keeping data.
  `Network.set_snapshots` (`repos/PyPSA/pypsa/network/index.py:49`) reindexes, so data on
  labels that change is lost.
- **Workaround (ran).** Before export, the hook relabels integer snapshot labels to hourly
  datetimes from 2000-01-01 in place (`_snapshots_data` and every `c.dynamic` frame, only the
  `timestep` level of a MultiIndex), and relabels a `snapshots` argument of the optimize call the
  same way. The lazy network opens from that export, so both builds see the same labels.
  Functions `stamped`, `stamped_arg`, `relabel_snapshots` in `baseline.py`.

## `--no-check` and the security-constrained call

`optimize_security_constrained` has no `consistency_check` argument, but passes `model_kwargs`
to `create_model`, which has one (`repos/PyPSA/pypsa/optimization/abstract.py:683-691`,
`optimization/optimize.py:820`) (read). The hook now sets
`model_kwargs={..., "consistency_check": False}` there. Effect (ran):
`scigrid_de_security_constrained` drops from 78 to 39 dynamic calls, the same as `scigrid_de`.

## Columns

- *static loaded / types held*: distinct `RecordSource.static` calls / component types in the
  record (`RecordSource.types()`, axis and standard-type catalogues included).
- *series read / held (dynamic calls)*: distinct `RecordSource.dynamic` calls for a series the
  record holds / series the record holds (attributes whose rows vary over `snapshot`, as
  `RecordSource.dynamic` decides at `lazy.py:201`); in brackets all `dynamic` calls. A call for
  a series the record does not hold returns an empty frame (read, `lazy.py:208`).
- *main callers*: the first PyPSA frame outside the data plumbing. A frame is loaded once and
  then cached (ran: no frame loads twice per case), so a caller is the **first** reader, not
  the only one.

## Consistency check on (`baseline.json`)

| case | model equal? | static loaded / types held | series read / held (dynamic calls) | piecewise calls | main callers (loads) |
|---|---|---|---|---|---|
| ac_dc_meshed | yes | 10 / 10 | 5 / 5 (70) | 7 | `check_nans_for_component_default_attrs` 41, `check_time_series` 29, `_breakpoint` 6 |
| ac_dc_meshed_operational_limit | yes | 10 / 10 | 5 / 5 (70) | 7 | `check_nans_for_component_default_attrs` 41, `check_time_series` 29, `_breakpoint` 6 |
| ac_dc_meshed_stochastic | yes | 8 / 10 | 5 / 5 (70) | 7 | `check_nans_for_component_default_attrs` 41, `check_time_series` 29, `_breakpoint` 6 |
| ac_dc_meshed_snapshot_subset | yes | 10 / 10 | 5 / 5 (70) | 7 | `check_nans_for_component_default_attrs` 41, `check_time_series` 29, `_breakpoint` 6 |
| ac_dc_meshed_inactive_unit | yes | 10 / 10 | 5 / 5 (70) | 7 | `check_nans_for_component_default_attrs` 41, `check_time_series` 29, `_breakpoint` 6 |
| storage_hvdc | yes | 11 / 11 | 9 / 9 (96) | 9 | `check_nans_for_component_default_attrs` 52, `check_time_series` 44, `_breakpoint` 8 |
| storage_hvdc_operational_limit | yes | 11 / 11 | 9 / 9 (96) | 9 | `check_nans_for_component_default_attrs` 52, `check_time_series` 44, `_breakpoint` 8 |
| scigrid_de | yes | 11 / 11 | 5 / 5 (78) | 7 | `check_nans_for_component_default_attrs` 45, `check_time_series` 33, `_breakpoint` 6 |
| scigrid_de_security_constrained | yes | 11 / 11 | 5 / 5 (78) | 7 | `check_nans_for_component_default_attrs` 45, `check_time_series` 33, `_breakpoint` 6 |
| scigrid_de_transmission_losses | yes | 11 / 11 | 5 / 5 (78) | 7 | `check_nans_for_component_default_attrs` 45, `check_time_series` 33, `_breakpoint` 6 |
| model_energy | yes | 11 / 11 | 9 / 9 (114) | 10 | `check_time_series` 58, `check_nans_for_component_default_attrs` 56, `_breakpoint` 9 |
| stochastic_network | yes | 6 / 8 | 1 / 1 (36) | 3 | `check_nans_for_component_default_attrs` 21, `check_time_series` 15, `_bus_pointers` 2 |
| multi_period \* | yes | 9 / 9 | 2 / 2 (43) | 4 | `check_nans_for_component_default_attrs` 27, `check_time_series` 16, `_bus_pointers` 4 |
| multi_period_expansion_limits \* | yes | 9 / 9 | 2 / 2 (45) | 4 | `check_nans_for_component_default_attrs` 27, `check_time_series` 18, `_bus_pointers` 5 |
| multi_period_growth_limit \* | yes | 9 / 9 | 2 / 2 (43) | 4 | `check_nans_for_component_default_attrs` 27, `check_time_series` 16, `_bus_pointers` 4 |
| multi_period_storage_primary_energy \* | yes | 10 / 10 | 3 / 3 (71) | 6 | `check_nans_for_component_default_attrs` 38, `check_time_series` 33, `_bus_pointers` 6 |
| multi_period_storage_stochastic \* | yes | 8 / 10 | 3 / 3 (69) | 6 | `check_nans_for_component_default_attrs` 38, `check_time_series` 31, `_breakpoint` 5 |
| unit_commitment \* | yes | 8 / 8 | 2 / 2 (36) | 3 | `check_nans_for_component_default_attrs` 21, `check_time_series` 15, `_bus_pointers` 4 |
| unit_commitment_link \* | yes | 9 / 9 | 3 / 3 (61) | 6 | `check_nans_for_component_default_attrs` 35, `check_time_series` 26, `_breakpoint` 5 |
| unit_commitment_extendable \* | yes | 8 / 8 | 2 / 2 (36) | 3 | `check_nans_for_component_default_attrs` 21, `check_time_series` 15, `_bus_pointers` 4 |
| unit_commitment_extendable_linearized \* | yes | 8 / 8 | 2 / 2 (36) | 3 | `check_nans_for_component_default_attrs` 21, `check_time_series` 15, `_bus_pointers` 4 |
| unit_commitment_linearized \* | yes | 8 / 8 | 2 / 2 (36) | 3 | `check_nans_for_component_default_attrs` 21, `check_time_series` 15, `_bus_pointers` 4 |
| piecewise_costs \* | yes | 8 / 8 | 2 / 2 (36) | 3 | `check_nans_for_component_default_attrs` 21, `check_time_series` 15, `_bus_pointers` 4 |
| multiport_process \* | yes | 9 / 9 | 3 / 3 (64) | 6 | `check_nans_for_component_default_attrs` 36, `check_time_series` 28, `_breakpoint` 5 |

## Consistency check off (`baseline-nocheck.json`)

| case | model equal? | static loaded / types held | series read / held (dynamic calls) | piecewise calls | main callers (loads) |
|---|---|---|---|---|---|
| ac_dc_meshed | yes | 10 / 10 | 5 / 5 (32) | 7 | `_numeric` 23, `_check_invariants` 9, `_set_dynamic_data` 8 |
| ac_dc_meshed_operational_limit | yes | 10 / 10 | 5 / 5 (32) | 7 | `_numeric` 23, `_check_invariants` 9, `_set_dynamic_data` 8 |
| ac_dc_meshed_stochastic | yes | 8 / 10 | 5 / 5 (32) | 7 | `da` 23, `_set_dynamic_data` 8, `_check_invariants` 7 |
| ac_dc_meshed_snapshot_subset | yes | 10 / 10 | 5 / 5 (32) | 7 | `_numeric` 23, `_check_invariants` 9, `_set_dynamic_data` 8 |
| ac_dc_meshed_inactive_unit | yes | 10 / 10 | 5 / 5 (32) | 7 | `_numeric` 23, `_check_invariants` 9, `_set_dynamic_data` 8 |
| storage_hvdc | yes | 11 / 11 | 9 / 9 (50) | 9 | `_numeric` 37, `_set_dynamic_data` 12, `_check_invariants` 10 |
| storage_hvdc_operational_limit | yes | 11 / 11 | 9 / 9 (50) | 9 | `_numeric` 37, `_set_dynamic_data` 12, `_check_invariants` 10 |
| scigrid_de | yes | 11 / 11 | 5 / 5 (39) | 7 | `_numeric` 27, `_set_dynamic_data` 11, `_check_invariants` 9 |
| scigrid_de_security_constrained | yes | 11 / 11 | 5 / 5 (39) | 7 | `_numeric` 27, `_set_dynamic_data` 11, `_check_invariants` 7 |
| scigrid_de_transmission_losses | yes | 11 / 11 | 5 / 5 (39) | 7 | `_numeric` 27, `_set_dynamic_data` 11, `_check_invariants` 9 |
| model_energy | yes | 11 / 11 | 8 / 9 (63) | 10 | `_numeric` 48, `_set_dynamic_data` 12, `_check_invariants` 9 |
| stochastic_network | yes | 6 / 8 | 1 / 1 (14) | 3 | `da` 10, `_check_invariants` 4, `_set_dynamic_data` 3 |
| multi_period \* | yes | 9 / 9 | 2 / 2 (17) | 4 | `_numeric` 11, `_check_invariants` 7, `_set_dynamic_data` 5 |
| multi_period_expansion_limits \* | yes | 9 / 9 | 2 / 2 (18) | 4 | `_numeric` 12, `_check_invariants` 8, `_set_dynamic_data` 5 |
| multi_period_growth_limit \* | yes | 9 / 9 | 2 / 2 (17) | 4 | `_numeric` 11, `_check_invariants` 7, `_set_dynamic_data` 5 |
| multi_period_storage_primary_energy \* | yes | 10 / 10 | 3 / 3 (35) | 6 | `_numeric` 26, `_check_invariants` 9, `_set_dynamic_data` 8 |
| multi_period_storage_stochastic \* | yes | 8 / 10 | 3 / 3 (34) | 6 | `da` 25, `_set_dynamic_data` 8, `_check_invariants` 6 |
| unit_commitment \* | yes | 8 / 8 | 2 / 2 (17) | 3 | `_numeric` 10, `_check_invariants` 6, `_set_dynamic_data` 5 |
| unit_commitment_link \* | yes | 9 / 9 | 3 / 3 (31) | 6 | `_numeric` 21, `_set_dynamic_data` 8, `_check_invariants` 7 |
| unit_commitment_extendable \* | yes | 8 / 8 | 2 / 2 (17) | 3 | `_numeric` 7, `_check_invariants` 6, `_set_dynamic_data` 5 |
| unit_commitment_extendable_linearized \* | yes | 8 / 8 | 2 / 2 (17) | 3 | `check_no_modular_committables` 6, `_set_dynamic_data` 6, `_numeric` 5 |
| unit_commitment_linearized \* | yes | 8 / 8 | 2 / 2 (17) | 3 | `_numeric` 8, `check_no_modular_committables` 6, `_set_dynamic_data` 6 |
| piecewise_costs \* | yes | 8 / 8 | 2 / 2 (15) | 3 | `_numeric` 11, `_check_invariants` 6, `_set_dynamic_data` 3 |
| multiport_process \* | yes | 9 / 9 | 3 / 3 (31) | 6 | `_numeric` 23, `_check_invariants` 7, `_set_dynamic_data` 7 |

## What loads and why

Paths are relative to `repos/PyPSA/pypsa/`. Counts are summed over the 24 cases (ran). The
role (build, check, results) comes from the code (read) unless marked inferred.

**Spec build: needs the data**

- `optimization/spec/sources.py:519` `_numeric`: the source that turns `c.dynamic[attr]` into
  arrays. 440 `dynamic` calls without the check; first reader of every held series there. It
  asks for every numeric attribute, held or not, so most calls return empty frames.
- `optimization/spec/sources.py:476` `da`: the same for networks with scenarios, where
  `_numeric` returns None (`sources.py:512`). 58 calls.
- `optimization/spec/_piecewise.py:79` `_breakpoint`: collects curve breakpoints from
  `c.piecewise` of every unit type. All 114 `piecewise` calls in both modes, for every case,
  with or without curves.
- `optimization/spec/_commitment.py:106` `_big_m`, `optimization/spec/_storage.py:47`,
  `optimization/flow_based.py:100` `_build_domain`: build sources, a few calls each.
- `network/power_flow.py:827,887,891` `calculate_dependent_values` and
  `network/power_flow.py:432,439,484` `apply_line_types`/`apply_transformer_types`: the build
  calls `n.calculate_dependent_values()` (`optimization/spec/build.py:117`). Static frames.
- `networks.py:1411` `determine_network_topology`: reads the `SubNetwork` frame. The caller
  outside `networks.py` is not on the recorded frame; the build calls it from
  `optimization/spec/_passive_branch.py:298` (inferred).

**Checks: need the data only to check it**

- `consistency.py:926` `check_nans_for_component_default_attrs` (854 `dynamic` calls) and
  `consistency.py:311` `check_time_series` (648): `n.consistency_check()`, on by default. They
  request every dynamic attribute, outputs such as `mu_*` included. They read the held series
  first, before the build would. This is the whole difference between the modes: 32 vs 70
  `dynamic` calls for `ac_dc_meshed`, same series read.
- `consistency.py:49` `_bus_pointers`, `:155` `check_for_unknown_carriers`, `:822`
  `check_investment_periods`: the same check, static frames.
- `optimization/spec/checks.py:63,66` `_check_invariants`: first reader of every static frame
  when the consistency check is off. It runs in the spec's own `check()`
  (`optimization/spec/checks.py:228`), which `optimization/spec/build.py:109` calls
  unconditionally, so `consistency_check=False` does not turn it off. The build needs the
  static frames anyway (inferred: every source reads `c.static`).
- `optimization/spec/checks.py:200` `_has_costs` (marginal cost, piecewise and dynamic) and
  `optimization/spec/checks.py:118-119` `_check_tightening` (commitment costs): the same
  always-on spec `check()`.
- `consistency.py:1663` `check_no_modular_committables`: called from
  `optimization/optimize.py:946` for linearised unit commitment, regardless of
  `consistency_check`.

**After the solve: writing results, neither build nor check**

- `optimization/common.py:67` `_set_dynamic_data` (183 calls): writing a result reads the
  existing output frame (`p`, `marginal_price`, ...), which a record of inputs does not hold.
- `optimization/optimize.py:1579` and `network/descriptors.py:152` (via
  `optimization/optimize.py:1585`): `post_processing`.

## Observations

- In every case the lazy build reads all series the record holds, except `Store.p_max_pu` in
  `model_energy`: only `check_time_series` reads it; the spec build never asks for it (ran).
  Whether the spec should use it is open; this baseline compares spec with spec, not with
  the classic build.
- Stochastic cases (`ac_dc_meshed_stochastic`, `stochastic_network`,
  `multi_period_storage_stochastic`) never load the `LineType` and `TransformerType`
  catalogues; the others load them via `_check_invariants` or `_bus_pointers` (ran).
- Timings are not reported: PyPSA test suites ran on the same machine at the same time.
