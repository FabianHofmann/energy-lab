# spec-on-record, steps 2–3: the direct path

Question: can the spec build hand linopy its plain keys (no `@source`) as
DuckDB relations read off the record, with dims named as the spec names
them? For each key that stays on pandas, why?

Code: PyPSA `exp/spec-on-record` at `9104840f`,
`pypsa/optimization/spec/record.py`; linopy `exp/spec-on-record` at
`658bed03` (step 3, the object-index fix). Inside `record.direct()` the
build passes linopy a `RecordSources` wrapper. `NetworkSources` is
unchanged. Run: `uv run python experiments/spec-on-record/direct.py OUT.md`.
Test: `uv run pytest repos/PyPSA/test/test_optimization_spec_record.py`.

## Result

- All 12 record cases build a model equal to the in-memory build
  (`linopy.testing.assert_model_equal` after HiGHS). Ran.
- 24 to 87 keys per case go direct, keys with a `snapshot` dim included.
  Ran. Each is one DuckDB relation per key: `RecordSource` rows, settled by
  `datarecord.settle` over the build's units, scenarios and snapshots, with
  the schema default as one more row that is NULL in every dim (so the
  broadcast rule fills every cell no stored row names).
- Every key of step 2's `object-snapshots` refusal now goes direct
  (direct = step-2 direct + step-2 object-snapshots in every case). Ran.
- Keys both paths read: `<C>_p_nom_extendable`, `<C>_s_nom_extendable`,
  `Line_s_nom`. Providers read them through `NetworkSources.da` too, so
  serving them direct saves no pandas read. Ran.

Keys per case (unique keys read; codes below):

| case | direct | provider | not-record | rewritten | filled | no-column |
| --- | --- | --- | --- | --- | --- | --- |
| ac_dc_meshed (also its 4 variants) | 47 | 140 | 35 | 2 | 1 | 0 |
| storage_hvdc | 72 | 146 | 24 | 2 | 1 | 0 |
| storage_hvdc_operational_limit | 71 | 146 | 24 | 2 | 1 | 0 |
| scigrid_de (also security-constrained, transmission losses) | 54 | 111–117 | 24 | 2 | 2 | 1 |
| model_energy | 87 | 124 | 15 | 2 | 0 | 0 |
| stochastic_network | 24 | 91 | 40 | 0 | 0 | 0 |

Reasons (`record.py` constants):

| code | reason |
| --- | --- |
| provider | `@source`: a provider derives it through pandas (dimensions included) |
| not-record | the component type has no members in the record, so `c._source` is in memory |
| rewritten | `calculate_dependent_values` writes it into memory before the build (Line/Link/Store `carrier`, Transformer `s_nom`) |
| filled | the component lacks the attribute; `NetworkSources` fills the spec's `missing` value |
| no-column | the relation's column is not in the record's members relation (Transformer `carrier`) |

Coded but not hit by these cases: multi-period snapshots relabelled, a
dim the record does not key the attribute by, no unit dim, attribute not
in the record schema, a series attribute the spec holds static, a
relation not keyed by the units, a relation column per scenario.

## Step 3: the snapshot root cause

The bug was in linopy, not in PyPSA's declaration. Read and ran.

- `linopy/long.py::_family` classifies an object index by its values: an
  object index of `Timestamp`s is family `datetime`. But `_as_polars`
  turned that index into a polars `Object` series, and `_lookup` then cast
  the table's datetime column to `Object`, which polars refuses. The pandas
  path does not hit it: a pandas column goes through `index.get_indexer`.
  An object index of ints failed the same way (`casting from Int64 to
  FixedSizeBinary(8)`), and an object index of tz-aware `Timestamp`s was
  classed naive, so it refused a tz-aware column. Ran (new test cases).
- The contract (`doc/user-guide/spec-data.md`, "Label types") says labels
  match by dtype family and by value within a family. It says nothing of
  the index's storage dtype, so this was a bug, not a limit by design.
- Fix (linopy `658bed03`): type an object index by its values with
  `infer_objects()`, in `_as_polars` (`long.py:101`) and in `_family`
  (`long.py:74`). 4 new cases in `test/test_long.py::KEY_DTYPES`. Ran:
  `test_long.py` and `test_spec_*.py` 1042 passed, `test_store_conformance.py`
  378 passed.
- PyPSA's `snapshot: {dtype: str}` stays. `str` in linopy accepts any
  object index, which is what PyPSA's labels need (datetime, int, str or
  tuple). Declaring `datetime` would refuse int snapshots. Inferred.
- PyPSA (`9104840f`): drop the `OBJECT_SNAPSHOTS` refusal. Ran:
  `test_optimization_spec_record.py` 22 passed, the other
  `test_optimization_spec*.py` 202 passed, 1 xfailed.
- MRE: `experiments/spec-on-record/mre-linopy-object-index.py`. At linopy
  `bec6acf` it prints the pandas result, then raises
  `polars.exceptions.InvalidOperationError: casting from Datetime('μs') to
  Object not supported`. At `658bed03` both lines print `[1. 2.]`. Ran.

Still refused: multi-period snapshots (`RELABELLED`). Their model labels
are `(period, timestep)` tuples, and linopy reads no tuple label from a
table. Ran, with a flat tuple index as coords:

| table | result |
| --- | --- |
| pandas frame, tuple column | matches (`[nan 2.]`) |
| DuckDB relation, `STRUCT(period, timestep)` column | `TypeError: Column 'snapshot' has unsupported dtype Struct({'period': Int32, 'timestep': Datetime(time_unit='us', time_zone=None)})` |
| same relation, `.df()` | `TypeError: unhashable type: 'dict'` |

No record case is multi-period, so this costs nothing here. Int snapshots
never reach this path: the record export refuses them.

## Reaches into private names

| where | reaches | proposed public interface |
| --- | --- | --- |
| `pypsa/optimization/spec/record.py:167,301` | `Components._source` | `Components.source`, or `c.record` (None when in memory) |
| `record.py:312` | `RecordSource._attributes(ctype)` | `RecordSource.rows(ctype, attr) -> (relation, Flags)` and `RecordSource.members(ctype)`, PyPSA-named, ports unpacked |
| `record.py:306` | `RecordSource._con` | `RecordSource.connection` |
| `record.py:159,163` | `NetworkSources._providers`, `_component` | `NetworkSources.provided(name)`, `NetworkSources.component(name)` |
| `record.py:100,107` | `NetworkSources._derived`, instance wrap of `NetworkSources.da` | a read log on `NetworkSources` |
| `record.py:339` | workaround: default as a NULL-in-every-dim row | datarecord gap D1 below |

## Gaps per package

PyPSA

- Multi-period models relabel snapshots as `(period, timestep)` tuples, so
  their snapshot keys stay on pandas (linopy gap below).
- No change tracking. `WRITTEN` in `record.py` is a hand-kept list of what
  `calculate_dependent_values`, `apply_line_types` and
  `apply_transformer_types` write. It over-refuses (Transformer `s_nom` is
  written only for typed transformers) and misses any user edit after open.
  Proposal: a per-component set of attributes written since open, or
  export dependent values to the record.
- Most plain parameters are `missing: refused` although PyPSA has a
  default. The direct path must therefore densify. Proposal: declare
  `missing: <registry default>`; linopy then fills holes and the record's
  sparse rows go as they are.
- The backend reaches above (`_source`, `_attributes`, `_con`).
- The `spec` extra pins linopy `4e78d4ea`; the direct path needs the linopy
  fix merged and the pin bumped.

datarecord

- No public read of an attribute over label relations densified with its
  schema default. Workaround: union one row NULL in every dim holding
  `schema.default_for(attr, ctype=...)`, then `settle`. Proposal:
  `settle(rel, labels, flags, default=...)` or `Record.dense(attr, labels)`.
- `settle` broadcasts only dims present as columns; a dim in `labels` that
  the rows lack must be added as a NULL column by hand. Proposal: treat a
  dim in `labels` missing from `rel` as broadcast.

linopy

- Fixed on `exp/spec-on-record`: an object index is matched against a
  polars or Arrow table by its values (step 3 above). Upstream PR pending.
- A dim with tuple labels has no table form: a struct column is refused
  and two key columns cannot feed one dim. Proposal: accept a `STRUCT`
  column (or several key columns) for a dim whose labels are tuples.
- Dimension sources must be an index, not a table. By design; all
  dimensions here are providers anyway.

mathspec

- None found. It has a `datetime` dtype; PyPSA keeps `str` because its
  snapshot labels are not always datetimes.

## Per key

All keys of the 12 cases, grouped by reason. "by case" means direct where
the component has record members and on pandas where it has none.
"read by pandas too" lists keys a provider also read through
`NetworkSources`.


#### @source: a provider derives it through pandas (166)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `{Line,Transformer}_BODF` | no |  |
| `Generator` | no |  |
| `{,Outage}_Line` | no |  |
| `Link` | no |  |
| `Load` | no |  |
| `Process` | no |  |
| `StorageUnit` | no |  |
| `Store` | no |  |
| `{,Outage}_Transformer` | no |  |
| `{Generator,Line,Link,Load,Process,StorageUnit,Store,Transformer}_active` | no |  |
| `{Generator,Line,Link,StorageUnit,Store,Transformer}_activity_mask` | no |  |
| `Bus_attached` | no |  |
| `breakpoint` | no |  |
| `bus` | no |  |
| `{Generator,Line,Link,Process,StorageUnit,Store,Transformer}_capital_cost` | no |  |
| `{Generator,Line,Link,StorageUnit,Store,Transformer}_capital_cost_curve_cost` | no |  |
| `{Generator,Line,Link,Process,StorageUnit,Store,Transformer}_capital_cost_curve_nom` | no |  |
| `{Generator,Line,Link,Process,StorageUnit,Store,Transformer}_capital_weight` | no |  |
| `carrier` | no |  |
| `GlobalConstraint_constant` | no |  |
| `GlobalConstraint_counts_snapshot` | no |  |
| `cut` | no |  |
| `cycle` | no |  |
| `{Line,Transformer}_cycle_weight` | no |  |
| `Store_cycles_max` | no |  |
| `StorageUnit_cyclic_state_of_charge_per_period` | no |  |
| `Store_e_cyclic_per_period` | no |  |
| `Store_e_initial_per_period` | no |  |
| `Store_e_nom_max` | no |  |
| `Store_e_nom_min` | no |  |
| `Store_e_nom_mod` | no |  |
| `Link_efficiency` | no |  |
| `{Generator,Link}_efficiency_curve_p` | no |  |
| `{Line,Link}_expansion_cost_weight` | no |  |
| `{,Bus}_flow_based_domain` | no |  |
| `Bus_flow_based_zone` | no |  |
| `global_constraint` | no |  |
| `Cycle_in_basis` | no |  |
| `{StorageUnit,Store}_inactive_snapshots` | no |  |
| `{Line,Transformer}_loss_max` | no |  |
| `{Line,Transformer}_loss_offset` | no |  |
| `{Line,Transformer}_loss_slope` | no |  |
| `{Generator,Link}_maintainable` | no |  |
| `{Generator,Link,Process}_maintenance_cover` | no |  |
| `{Generator,Link,StorageUnit,Store}_marginal_cost_curve_cost` | no |  |
| `{Generator,Link,Process,StorageUnit,Store}_marginal_cost_curve_p` | no |  |
| `Carrier_max_growth` | no |  |
| `CVaR_omega` | no |  |
| `{StorageUnit,Store}_opens_late` | no |  |
| `{Generator,StorageUnit,Store}_operational_limit_weight` | no |  |
| `outage` | no |  |
| `{Generator,Link,StorageUnit}_p_nom_max` | no |  |
| `{Generator,Link,StorageUnit}_p_nom_min` | no |  |
| `{Generator,Link,StorageUnit}_p_nom_mod` | no |  |
| `period` | no |  |
| `period_weighting_objective` | no |  |
| `period_weighting_years` | no |  |
| `Transformer_phase_shift_cycle_weight` | no |  |
| `Transformer_phase_shift_varying` | no |  |
| `Transformer_phase_shift_weight` | no |  |
| `port` | no |  |
| `Link_port_Link` | no |  |
| `Process_port_Process` | no |  |
| `{Link,Process}_port_bus` | no |  |
| `Link_port_delay` | no |  |
| `{Link,Process}_port_delay_source` | no |  |
| `{Generator,StorageUnit,Store}_primary_energy_weight` | no |  |
| `Process_rate` | no |  |
| `Process_rate_curve_p` | no |  |
| `{StorageUnit,Store}_retention` | no |  |
| `Line_s_nom_max` | no |  |
| `Line_s_nom_min` | no |  |
| `Line_s_nom_mod` | no |  |
| `Cycle_scale` | no |  |
| `scenario` | no |  |
| `scenario_weight` | no |  |
| `GlobalConstraint_sense` | no |  |
| `snapshot` | no |  |
| `snapshot_period` | no |  |
| `snapshot_weighting_generators` | no |  |
| `snapshot_weighting_objective` | no |  |
| `snapshot_weighting_stores` | no |  |
| `Store_split_dispatch` | no |  |
| `StorageUnit_state_of_charge_initial_per_period` | no |  |
| `{Generator,Line,Link,Process,StorageUnit,Store}_tech_capacity_weight` | no |  |
| `transmission_losses` | no |  |
| `GlobalConstraint_type` | no |  |
| `{Line,Transformer}_v_ang_max` | no |  |
| `{Line,Link}_volume_weight` | no |  |

#### direct (64)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `{Generator,Load}_bus` | yes |  |
| `Generator_carrier` | yes |  |
| `{Generator,Link}_committable` | yes |  |
| `Store_e_max_pu` | yes |  |
| `Store_e_min_pu` | yes |  |
| `Store_e_nom_set` | yes |  |
| `Store_e_set` | yes |  |
| `{Generator,Link,Store}_e_sum_max` | yes |  |
| `{Generator,Link,Store}_e_sum_min` | yes |  |
| `{StorageUnit,Store}_efficiency_dispatch` | yes |  |
| `{StorageUnit,Store}_efficiency_store` | yes |  |
| `{Generator,Link}_maintenance_pu` | yes |  |
| `Generator_marginal_cost` | yes |  |
| `Generator_marginal_cost_quadratic` | yes |  |
| `{StorageUnit,Store}_max_hours` | yes |  |
| `StorageUnit_p_dispatch_set` | yes |  |
| `{Generator,Link,StorageUnit}_p_max_pu` | yes |  |
| `{Generator,Link,StorageUnit,Store}_p_min_pu` | yes |  |
| `{Generator,Link,StorageUnit}_p_nom` | yes |  |
| `Generator_p_nom_extendable` | yes | Generator_p_nom_extendable |
| `{Generator,Link,StorageUnit}_p_nom_set` | yes |  |
| `{Generator,Link,Load,StorageUnit,Store}_p_set` | yes |  |
| `StorageUnit_p_store_set` | yes |  |
| `{Generator,Link}_ramp_limit_down` | yes |  |
| `{Generator,Link}_ramp_limit_shut_down` | yes |  |
| `{Generator,Link}_ramp_limit_start_up` | yes |  |
| `{Generator,Link}_ramp_limit_up` | yes |  |
| `{Line,Transformer}_s_max_pu` | yes | Line_s_max_pu, Transformer_s_max_pu |
| `Line_s_nom` | yes | Line_s_nom |
| `Line_s_nom_set` | yes |  |
| `Generator_shut_down_cost` | yes |  |
| `{Generator,Load}_sign` | yes |  |
| `Generator_stand_by_cost` | yes |  |
| `Generator_start_up_cost` | yes |  |
| `StorageUnit_state_of_charge_set` | yes |  |

#### component not read from a record / direct (35)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `{StorageUnit,Store}_bus` | by case |  |
| `{Line,Transformer}_bus0` | by case |  |
| `{Line,Transformer}_bus1` | by case |  |
| `StorageUnit_carrier` | by case |  |
| `StorageUnit_cyclic_state_of_charge` | by case |  |
| `Store_e_cyclic` | by case |  |
| `Store_e_initial` | by case |  |
| `Store_e_nom_extendable` | by case | Store_e_nom_extendable |
| `{StorageUnit,Store}_inflow` | by case |  |
| `{Link,StorageUnit,Store}_marginal_cost` | by case |  |
| `Store_marginal_cost_dispatch` | by case |  |
| `{Link,StorageUnit,Store}_marginal_cost_quadratic` | by case |  |
| `{StorageUnit,Store}_marginal_cost_storage` | by case |  |
| `Store_marginal_cost_store` | by case |  |
| `{Link,StorageUnit}_p_nom_extendable` | by case | Link_p_nom_extendable, StorageUnit_p_nom_extendable |
| `{Line,Transformer}_s_nom_extendable` | by case | Line_s_nom_extendable, Transformer_s_nom_extendable |
| `Link_shut_down_cost` | by case |  |
| `{StorageUnit,Store}_sign` | by case |  |
| `{StorageUnit,Store}_spill_cost` | by case |  |
| `Link_stand_by_cost` | by case |  |
| `Link_start_up_cost` | by case |  |
| `StorageUnit_state_of_charge_initial` | by case |  |

#### component not read from a record (7)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `Process_carrier` | no |  |
| `Process_marginal_cost` | no |  |
| `Process_marginal_cost_quadratic` | no |  |
| `Process_p_nom_extendable` | no |  |
| `Process_shut_down_cost` | no |  |
| `Process_stand_by_cost` | no |  |
| `Process_start_up_cost` | no |  |

#### component not read from a record / rewritten in memory before the build (calculate_dependent_values) (3)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `{Line,Link,Store}_carrier` | no |  |

#### filled: the component lacks the attribute (2)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `{Line,Transformer}_s_set` | no |  |

#### component not read from a record / relation column not in the record's members (1)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `Transformer_carrier` | no |  |

#### rewritten in memory before the build (calculate_dependent_values) (1)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `Transformer_s_nom` | no |  |
