# spec-on-record, step 2: the direct path

Question: can the spec build hand linopy its plain keys (no `@source`) as
DuckDB relations read off the record, with dims named as the spec names
them? For each key that stays on pandas, why?

Code: PyPSA `exp/spec-on-record` at `1921a488`,
`pypsa/optimization/spec/record.py`. Inside `record.direct()` the build
passes linopy a `RecordSources` wrapper. `NetworkSources` is unchanged.
Run: `uv run python experiments/spec-on-record/direct.py OUT.md`. Test:
`uv run pytest repos/PyPSA/test/test_optimization_spec_record.py`.

## Result

- All 12 record cases build a model equal to the in-memory build
  (`linopy.testing.assert_model_equal` after HiGHS). Ran.
- 13 to 39 keys per case go direct. Ran. Each is one DuckDB relation per
  key: `RecordSource` rows, settled by `datarecord.settle` over the build's
  units, scenarios and snapshots, with the schema default as one more row
  that is NULL in every dim (so the broadcast rule fills every cell no
  stored row names).
- No key with a `snapshot` dim goes direct. The spec declares `snapshot`
  as `str` and serves an object index of timestamps; linopy cannot match
  a datetime column against it. Ran: `polars.exceptions.InvalidOperationError:
  casting from Datetime('μs') to Object not supported` at
  `linopy/long.py:185` (`_lookup`). Declaring the index as datetime instead
  fails earlier: `SpecDataError: dimension 'snapshot' is declared 'str' and
  its values arrived as 'datetime'`. Ran (scratch patch, not committed).
- Keys both paths read: `<C>_p_nom_extendable`, `<C>_s_nom_extendable`,
  `Line_s_nom`. Providers read them through `NetworkSources.da` too, so
  serving them direct saves no pandas read. Ran.

Keys per case (unique keys read; codes below):

| case | direct | provider | object-snapshots | not-record | rewritten | filled | no-column |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ac_dc_meshed (also its 4 variants) | 25 | 140 | 22 | 35 | 2 | 1 | 0 |
| storage_hvdc | 37 | 146 | 35 | 24 | 2 | 1 | 0 |
| storage_hvdc_operational_limit | 36 | 146 | 35 | 24 | 2 | 1 | 0 |
| scigrid_de (also security-constrained, transmission losses) | 28 | 111–117 | 26 | 24 | 2 | 2 | 1 |
| model_energy | 39 | 124 | 48 | 15 | 2 | 0 | 0 |
| stochastic_network | 13 | 91 | 11 | 40 | 0 | 0 | 0 |

Reasons (`record.py` constants):

| code | reason |
| --- | --- |
| provider | `@source`: a provider derives it through pandas (dimensions included) |
| object-snapshots | the `snapshot` labels are an object index, which linopy matches no datetime column against |
| not-record | the component type has no members in the record, so `c._source` is in memory |
| rewritten | `calculate_dependent_values` writes it into memory before the build (Line/Link/Store `carrier`, Transformer `s_nom`) |
| filled | the component lacks the attribute; `NetworkSources` fills the spec's `missing` value |
| no-column | the relation's column is not in the record's members relation (Transformer `carrier`) |

Coded but not hit by these cases: multi-period snapshots relabelled, a
dim the record does not key the attribute by, no unit dim, attribute not
in the record schema, a series attribute the spec holds static, a
relation not keyed by the units, a relation column per scenario.

## Reaches into private names

| where | reaches | proposed public interface |
| --- | --- | --- |
| `pypsa/optimization/spec/record.py:168,303` | `Components._source` | `Components.source`, or `c.record` (None when in memory) |
| `record.py:314` | `RecordSource._attributes(ctype)` | `RecordSource.rows(ctype, attr) -> (relation, Flags)` and `RecordSource.members(ctype)`, PyPSA-named, ports unpacked |
| `record.py:308` | `RecordSource._con` | `RecordSource.connection` |
| `record.py:160,164` | `NetworkSources._providers`, `_component` | `NetworkSources.provided(name)`, `NetworkSources.component(name)` |
| `record.py:100,107` | `NetworkSources._derived`, instance wrap of `NetworkSources.da` | a read log on `NetworkSources` |
| `record.py:342` | workaround: default as a NULL-in-every-dim row | datarecord gap D1 below |

## Gaps per package

PyPSA

- The spec declares `snapshot: {dtype: str}` and `NetworkSources.snapshots`
  is an object index "so any PyPSA label passes". This keeps every
  snapshot-keyed key on pandas (33 keys, 17 more on types without members). Proposal: declare `snapshot`
  with the network's label dtype (a layer override per build), or serve a
  typed index.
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

datarecord

- No public read of an attribute over label relations densified with its
  schema default. Workaround: union one row NULL in every dim holding
  `schema.default_for(attr, ctype=...)`, then `settle`. Proposal:
  `settle(rel, labels, flags, default=...)` or `Record.dense(attr, labels)`.
- `settle` broadcasts only dims present as columns; a dim in `labels` that
  the rows lack must be added as a NULL column by hand. Proposal: treat a
  dim in `labels` missing from `rel` as broadcast.

linopy

- `long._lookup` / `_as_polars`: an object index of timestamps becomes a
  polars Object series, and a datetime column cannot be cast to it (error
  above; same finding as `spec-on-datarecord-backend`). Proposal: match an
  object index whose inferred family is known by value
  (`index.get_indexer`), or convert it to the family's polars dtype.
- Dimension sources must be an index, not a table. By design; all
  dimensions here are providers anyway.

mathspec

- None found. It has a `datetime` dtype; the `str` declaration is PyPSA's
  choice.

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

#### snapshot labels are an object index, which linopy matches no datetime column against (33)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `Store_e_max_pu` | no |  |
| `Store_e_min_pu` | no |  |
| `Store_e_set` | no |  |
| `{StorageUnit,Store}_efficiency_dispatch` | no |  |
| `{StorageUnit,Store}_efficiency_store` | no |  |
| `Generator_marginal_cost` | no |  |
| `Generator_marginal_cost_quadratic` | no |  |
| `StorageUnit_p_dispatch_set` | no |  |
| `{Generator,Link,StorageUnit}_p_max_pu` | no |  |
| `{Generator,Link,StorageUnit,Store}_p_min_pu` | no |  |
| `{Generator,Link,Load,StorageUnit,Store}_p_set` | no |  |
| `StorageUnit_p_store_set` | no |  |
| `{Generator,Link}_ramp_limit_down` | no |  |
| `{Generator,Link}_ramp_limit_up` | no |  |
| `{Line,Transformer}_s_max_pu` | no |  |
| `Generator_shut_down_cost` | no |  |
| `Generator_stand_by_cost` | no |  |
| `Generator_start_up_cost` | no |  |
| `StorageUnit_state_of_charge_set` | no |  |

#### direct (31)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `{Generator,Load}_bus` | yes |  |
| `Generator_carrier` | yes |  |
| `{Generator,Link}_committable` | yes |  |
| `Store_e_nom_set` | yes |  |
| `{Generator,Link,Store}_e_sum_max` | yes |  |
| `{Generator,Link,Store}_e_sum_min` | yes |  |
| `{Generator,Link}_maintenance_pu` | yes |  |
| `{StorageUnit,Store}_max_hours` | yes |  |
| `{Generator,Link,StorageUnit}_p_nom` | yes |  |
| `Generator_p_nom_extendable` | yes | Generator_p_nom_extendable |
| `{Generator,Link,StorageUnit}_p_nom_set` | yes |  |
| `{Generator,Link}_ramp_limit_shut_down` | yes |  |
| `{Generator,Link}_ramp_limit_start_up` | yes |  |
| `Line_s_nom` | yes | Line_s_nom |
| `Line_s_nom_set` | yes |  |
| `{Generator,Load}_sign` | yes |  |

#### component not read from a record / direct (18)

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
| `{Link,StorageUnit}_p_nom_extendable` | by case | Link_p_nom_extendable, StorageUnit_p_nom_extendable |
| `{Line,Transformer}_s_nom_extendable` | by case | Line_s_nom_extendable, Transformer_s_nom_extendable |
| `{StorageUnit,Store}_sign` | by case |  |
| `StorageUnit_state_of_charge_initial` | by case |  |

#### component not read from a record / snapshot labels are an object index, which linopy matches no datetime column against (17)

| key pattern | direct? | read by pandas too |
| --- | --- | --- |
| `{StorageUnit,Store}_inflow` | no |  |
| `{Link,StorageUnit,Store}_marginal_cost` | no |  |
| `Store_marginal_cost_dispatch` | no |  |
| `{Link,StorageUnit,Store}_marginal_cost_quadratic` | no |  |
| `{StorageUnit,Store}_marginal_cost_storage` | no |  |
| `Store_marginal_cost_store` | no |  |
| `Link_shut_down_cost` | no |  |
| `{StorageUnit,Store}_spill_cost` | no |  |
| `Link_stand_by_cost` | no |  |
| `Link_start_up_cost` | no |  |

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

