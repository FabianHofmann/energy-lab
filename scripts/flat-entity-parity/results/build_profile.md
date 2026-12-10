# Where the build time goes: flat `Model.from_spec` against v2 `create_model`
37 × 8760, PyPSA e13b46ba, linopy 3a6f4b53, datarecord 8da6aebd, mathspec 9a9ac290; 4 cores, one process at a time.

## Method
- `build_profile.py`: `--mode time` (median of 3 fresh processes, build only), `--mode phases` (one run, timers wrapped around the spec builder's steps; exclusive seconds per step and per declaration, plus dense and active cells), `--mode profile` (one run under `cProfile`). Raw timings: `build_profile.jsonl`.
- Both routes build through the same interpreter: v2's `create_model` also calls `Model.from_spec`, with `expressions=False` and one declaration per component type (132 declarations; flat has 42).
- `flat-static`: the six parameters that repeat a static value per snapshot (`efficiency`, `marginal_cost`, `efficiency_dispatch`, `efficiency_store`, `s_max_pu`, `p_min_pu`) declared and fed without `snapshot`; the named expression `power_min_pu` loses `snapshot` too. Spec edited in memory, nothing in `repos/` changed. Same variable and constraint counts as flat.
- This machine ran slower than for `measure.md` (same commits): v2 11.3 s against 7.5 s, flat 30.3 s against 18.8 s. The ratio is 2.7 here, 2.5 there. All seconds below are from this session.

## Timings (median of 3, min–max)
| variant | s |
|---|---:|
| v2 `create_model` | 11.3 (10.8–11.6) |
| flat `from_spec` | 30.3 (28.6–32.0) |
| flat, `expressions=False` | 19.7 (19.0–22.3) |
| flat-static | 28.2 (27.4–29.2) |
| flat-static, `expressions=False` | 16.2 (16.0–17.9) |

## Phases (one instrumented run, exclusive seconds)
| phase | flat | v2 |
|---|---:|---:|
| parse and lower the spec (v2: + `build_spec` 0.69) | 0.11 | 0.74 |
| attach sources | 0.06 | 0.22 |
| load tables into arrays (`Attached.read`) | 2.28 | 1.24 |
| `where` masks | 0.55 | 0.14 |
| data checks (assumptions, holes) | 0.87 | 0.32 |
| variables: bounds + `add_variables` | 0.63 + 0.55 | 0.07 + 0.95 |
| constraints: evaluate terms + `add_constraints` | 14.83 + 0.57 | 5.63 + 0.74 |
| objective | 0.69 | 1.24 |
| named expressions | 13.48 | – |
| v2 after the build (relabel, checks, constant) | – | 0.63 |
| total | 34.7 | 11.9 |

Slowest declarations (flat-static, no expressions; v2 counterparts): `energy_balance` 3.0 (Store + StorageUnit 1.0), `power_upper` + `power_lower` 5.5 (all `p` bounds 2.4), `power_set` 1.7 (94 % of its cells masked), `energy_upper` 1.6 (0.2), `nodal_balance` 1.5 (2.1), `global_constraint_upper` 1.0 (3.0). Dense cells: flat 30.8 M variables for 8.0 M active, 23.7 M constraints for 15.6 M; v2 8.7 M / 8.4 M and 21.8 M / 17.2 M.

Top 10 by cumulative time (`cProfile`). Flat (34.3 s): `from_spec`, `builder.build` 33.7, `_from_terms` 24.0, `_built` 17.7, `terms.materialised` 17.0, `_constraints` 16.5, `_expressions` 12.7, `context.kept` 9.2, `terms._combined` 8.0, `csr._interleaved` 7.9. v2 (14.7 s): `create_model`, `from_spec` 11.6, `_constraints` 7.3, `_from_terms` 6.5, `_built` 5.1, `terms.linear` 5.1, `context.kept` 4.2, `terms.table` 3.4, `terms.materialised` 3.0, `layers.build_spec` 2.3.
Most self time in flat: `_interleaved` 3.1, `terms._key` 3.0, `ndarray.repeat` 2.8, `coo_tocsr` 2.5, `numpy.full` 1.8, `xarray where` 1.7 s; v2 has none above 0.9 s.

## Causes of flat's extra 19.0 s
| cause | s | how known | change that removes it |
|---|---:|---|---|
| named expressions kept | 10.7 | measured: 30.3 → 19.7 | PyPSA `flat/build.py`: pass `expressions=False`, as v2 does; or linopy: make it the `from_spec` default |
| static tables repeated per snapshot | 3.5 | measured: 19.7 → 16.2 (2.1 with expressions on) | PyPSA `to_datarecord` schema and `flat.yaml`: declare static attributes without `snapshot`; or linopy `attach`: take a table that lacks a declared dim and broadcast it |
| dense allocation over all entities | ≈ 2.4 | inferred: declaration time × masked share, flat 3.4 s, v2 0.7 s, scaled to the median | PyPSA `flat.yaml`: declare `curve_*`, `power_set`, `spill`, `store_power` over subset dims; or linopy `spec/builder.py`: allocate only the rows `where` admits |
| interpreter's own overhead | ≈ 0.2 | inferred: parse, attach, `where`, checks 1.6 s flat, 1.4 s v2 | none needed |
| v2-only steps (relabel, checks, constant) | −0.6 | measured in phases | – |
| other: one row spans every type | ≈ 2.8 | inferred, the remainder | linopy `spec/terms.py`: materialise each case block over its matched rows, not over every row, so `_interleaved` takes the fast path |

Evidence for the last row: declarations without masked cells are still slower (`energy_balance` 3.0 against 1.0 s, `energy_upper` 1.6 against 0.2 s). Under `cProfile`, flat spends 3.1 s in `cases`/`matched` (v2 1.8) and 4.1 s in `_interleaved` (v2 1.3), which merges per-case blocks of unequal row counts.

## `open_network`: 8.8 s under `cProfile` (6.5 s unprofiled in `measure.md`)
`n.to_datarecord()` itself takes 0.5 s: it returns a lazy record. The time goes to writing it (`working_record`, 7.8 s):
| part | s |
|---|---:|
| `Store.write`: `refuse_unheld` (110 checks) | 1.8 |
| `Store.write`: `_written` (116 tables, Parquet 0.6) | 1.7 |
| `Store.write`: `_refuse_unordered` | 1.1 |
| `Store.write`: `attributes`, rest | 1.3 |
| `WorkingRecord.__init__` | 1.7 |
| `mathspec.to_spec`, `widened`, `to_datarecord` | 1.2 |

Across these, DuckDB spends 2.3 s binding 4936 relations and 1.3 s running 594 queries. To remove it: datarecord `store/write.py`: skip or batch the checks for a source that comes from `to_datarecord`.
