# f03_multiport

Status: **ported**, except piecewise port curves (f08). Links with any number of ports, Processes with a `rate` per port, and delayed ports (`delay`, `cyclic_delay`) match v2. No reference network runs as it is listed: both have integer snapshots (Fa), and `multilink` has a CO2 limit (Fb). v2 has no reference port: a Process's `p` is scaled by `rate` at every port, port 0 included, and the flat spec does the same.

## Parity

Run: `uv run python f03_multiport.py` in `scripts/flat-entity-parity`. v2 = `n.optimize(include_objective_constant=False)`; the constant is 0 on both networks. Dual = `nodal_balance` against `marginal_price`.

| Network | Type | Objective v2 | Objective flat | Rel. gap | Primal gap | Dual gap |
| --- | --- | --- | --- | --- | --- | --- |
| `multiport_process` (reference, stored baseline) | LP | 2571.4285714285716 | refused (Fa) | – | – | – |
| `multiport_process`, datetime snapshots (live) | LP | 2571.4285714285716 | 2571.4285714285716 | 0 | 1.8e-15 | 0 |
| `multilink` (reference, stored baseline) | LP | 1916.6666666666667 | refused (Fa, Fb) | – | – | – |
| `multilink`, datetime snapshots, no CO2 limit (live) | LP | 900.0 | 900.0 | 0 | 6 (not unique) | 0 |
| `multilink`, datetime snapshots, CO2 limit as `e_max_pu` (live) | LP | 1916.6666666666667 | 1916.6666666666667 | 0 | 25 (not unique) | 5.7e-14 |
| `multilink` as listed, v2's model fixed to that flat solution | LP | 1916.6666576666669 | – | 4.7e-9 | – | – |

The datetime variant only relabels the snapshots, so its v2 objective equals the stored one. The third `multilink` row states the CO2 limit as data: the limit `e_final - e_initial <= -50` of the Store `co2 atmosphere` is `e_max_pu = -0.05` in the last snapshot (`e_nom` 1000). Its objective equals the stored baseline. The last row checks the non-unique optimum: v2's model of the reference as listed, GlobalConstraint included, with `Link-p`, `Store-p`, `Store-e`, `Link-p_nom` and `Store-e_nom` held within 1e-7 of the flat values, is feasible and reaches the stored objective. The gap of 4.7e-9 is the 1e-7 band. Tests: `multiport_process`; `multiport` (a 4-port Link with a time-varying and a negative efficiency, a Process with a default `rate0` and a time-varying `rate2`); `delayed` (the same with uneven snapshot weightings, five delayed ports, cyclic and not, one longer than the horizon). Objective, every power and the chosen capacities match; prices match on the first two. The prices of `delayed` are not unique in v2 itself (two re-solves of v2 differ by 0.49).

## Lines (`git diff --numstat 3d5e9ece^..3d5e9ece`, added / removed)

flat YAML +51 / −10; flat Python (`record.py`) +70 / −1; tests +115 / −1; datarecord, linopy, mathspec 0. Workspace: `f03_multiport.py` 127.

v2 lines this feature needs. YAML: `traits/multiport.yaml` 116: ports, coefficient, delay and injection, about 70 lines, are ported; the curve parts, about 45, are not. `components/process.yaml` 20 and `components/link.yaml` 20 hold only the piecewise entry: not ported. Python: `_multiport.py` 140, all of it dead on the flat route. The record already holds ports and per-port values as long rows over `connection`, so `port_table`, `_port_field`, `_port_attribute`, `_coefficient` and `_port_delay` have nothing to do. `delays()` in `record.py` (66 lines, DuckDB) replaces `_port_delay_source` and, on this route, `get_delay_source_indexer` and `_delay_positions` (`components/_types/mixin/multiports.py:98-218`).

## Model size (variables / constraints / non-zeros)

| Network | flat | v2 |
| --- | --- | --- |
| `multiport_process`, datetime snapshots | 16 / 33 / 48 | 10 / 28 / 37 |
| `multilink`, CO2 limit as `e_max_pu` | 268 / 520 / 1035 | 318 / 648 / 1143 |

The flat model has a `power` and a `power_set` row per Load (f01). v2 has a `Store-p_store` per Store and snapshot, 70 here; the flat model has none.

## Findings

- **Fa (record).** `to_datarecord()` refuses integer snapshots, which both reference networks use: `pypsa.Network(snapshots=range(3)).to_datarecord()` raises `UnsupportedRecordError: the network has snapshots of dtype int64`. Same family as f01's Ff. The live variants relabel the snapshots as hourly datetimes and change nothing else.
- **Fb (other feature).** `multilink` has a `primary_energy` GlobalConstraint (f07).
- **Fc (what is shared).** One `connection_coefficient` covers all types by data: `rate` where the port has a row, else the port-0 sign at port 0, else `efficiency`. A Process differs from a Link only by which rows the record holds, and by one more type in the condition `power_rated`. The record stores a `rate` at every port of a Process, a default `rate0` too (measured). The assumption `process_port_has_a_rate` refuses a record that does not.
- **Fd (mathspec, cases).** Cases may not overlap; there is no "first match wins". So the port-0 case reads `connection[port] == 0 AND NOT rate`. Reproducer: dimensions `entity`, `port` (int), `connection: {over: [entity, port]}`; parameters `rate: {dims: [connection], missing: absent}`, `efficiency: {dims: [connection]}`; the expression `{dims: [connection], cases: {rated: {when: rate, expression: rate}, port0: {when: "connection[port] == 0", expression: "-1"}}, otherwise: efficiency}`. `mathspec.to_spec` raises "cases 'port0' and 'rated' both claim the value".
- **Fe (mathspec, tuple key).** With `power` over `[snapshot, entity]` and a relation `delay_source: {key: [connection, snapshot], values: {source: snapshot}}`, the expression `at(power, by=delay_source[source])` is refused: "is over 'connection' and its member 'entity', so the expression would pair every connection with every entity". The key's member `entity` is not matched to the operand's `entity`. v2's key `[UNIT, port, snapshot]` names the dimension itself and loads. The flat spec takes two steps: `connection_power = at(net_power, by=connection[entity])`, then `at(connection_power, by=delay_source[source])`. This is a helper expression, not a trick, but a tuple dimension costs it.
- **Ff (route data).** The delay source is not expressible in the spec: `delay` counts hours of `snapshot_weighting_generators` per connection, and `shift` takes a fixed number of snapshots. `delays()` derives the relation in DuckDB, a plain function of the record. `test_delay_sources_are_the_ones_optimize_uses` checks it row by row against PyPSA's indexer. It does not log v2's warning for a delay that falls between snapshot boundaries.
- **Fg (names).** The record holds a Generator's `efficiency` at its connection of port 0, under the same name as a Link's port efficiency. The spec never reads `efficiency` at port 0, so the two do not mix.

## Left out

Piecewise curves on `efficiency` and `rate` (`*_curve_*`, `p_piecewise`, `process.yaml`, `link.yaml`): f08. Not checked: whether a record with such a curve is refused or read as linear. Delays per investment period: no periods yet (f10). Commitment and ramping of a Process: f04, f05.
