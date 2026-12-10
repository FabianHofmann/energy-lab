# f08_piecewise

Status: **ported** for single-period models, with three small fixes in the owning packages (Fb, Fe, Ff) and two tables derived by the route (Fa, Fg). Stated: `marginal_cost` and `capital_cost` curves (convex as LP, non-convex as v2's MILP), the status gate of a committable unit, curves on `efficiency` and `rate` of Link and Process ports, the `efficiency` curve of a Generator in `primary_energy`, and the `method` of `piecewise_options`. Other options are refused (Fi). All three reference networks run, relabelled to hourly datetime snapshots, because `to_datarecord()` refuses integer and `now` snapshots.

## Where it lives

Seven entries under mathspec's native `piecewise:`. The record gives `<attr>_breakpoint` (x) and `<attr>_curve` (y) over the attribute's dims plus `breakpoint`. A curve is stated per unit of rating: `power_per_unit` is `power / p_nom` (`e_nom` for a Store), and `running_cost`, `arrival` and `primary_power` are each one cases expression, curve or line. The method is a condition per entity: `<attr>_as_lines` holds where no segment gets cheaper and the entity has no status. `piecewise_options` are an override of that condition (`curve_methods` in `record.py`). `linearized_uc.yaml` drops the gate and refuses a committable curved unit, as v2 does.

## Parity

Run: `uv run python f08_piecewise.py` in `scripts/flat-entity-parity`. v2 = `n.optimize(include_objective_constant=False)`. Primal = powers of Generator, Load, Process, Store, Link `p0`, StorageUnit `p_dispatch`, and capacities. Dual = `nodal_balance` against `Bus-nodal_balance`.

| Network | Type | Objective v2 | Objective flat | Rel. gap | Primal gap | Dual gap |
| --- | --- | --- | --- | --- | --- | --- |
| `piecewise_costs` | MILP | 7970.0 | 7970.0 | 0 | 0 | none (MILP) |
| `piecewise_convex_marginal` | LP | 50.0 | 50.0 | 0 | 0 | 3.0, not unique (Fj) |
| `piecewise_convex_capital`, option `lp` | LP | 100.0 | 100.0 | 0 | 0 | 0 |
| `off_the_kink` (convex marginal, load 60) | LP | 90.0 | 89.99999999999999 | 1.6e-16 | 1.4e-14 | 0 |
| `curved_costs` (test) | MILP | 20820.0 | 20820.0 | 0 | 0 | none |
| `curved_ports` (test) | MILP | 5825.833333333333 | 5825.833333333335 | 3.1e-16 | 1.1e-13 | none |
| `curved_primary` (test) | MILP | 8194.72222222222 | 8194.722222222215 | 6.7e-16 | 5.2e-14 | none |
| `curved_storage` (test) | LP | 320.0 | 320.0 | 0 | 1.4e-14 | 0 |

The three reference networks equal their stored baseline objectives, which are marked unique. v2's model of each **as listed**, fixed to the flat solution, stays optimal (gap at most 2.2e-9). Not compared: duals of the chord rows, which the two routes scale differently. Options: `lp` and `incremental` on the reference networks, an option for another component, and the linearized build with curves all equal v2 (tests and a scratch run).

## Lines (`git diff --numstat <hash>^..<hash>`)

| Part | + / − |
| --- | --- |
| flat YAML (`flat.yaml`, `linearized_uc.yaml`), PyPSA `e9bbbf77` | 340 / 10 |
| flat Python (`record.py`) | 153 / 9 |
| tests (`test_flat_entity.py`) | 350 / 2 |
| mathspec `9a9ac290`: source 8 / 6, tests 56 / 0, docs and changelog 5 / 0 | 69 / 6 |
| linopy `3a6f4b53`: source 13 / 6, tests 31 / 0 | 44 / 6 |
| datarecord `8da6aebd`: source 3 / 2, tests 8 / 0 | 11 / 2 |

Workspace: `f08_piecewise.py` 115. v2 lines this feature needs, counted by hand, so approximate: about 470 YAML (`traits/marginal_cost.yaml` 101, `capacity.yaml` 30, `commitment.yaml` 33, `storage.yaml` 32, `multiport.yaml` 116, `components/generator.yaml` 89, `link.yaml` 20, `process.yaml` 20, linearized UC 30) and about 280 Python (`spec/_piecewise.py` 113, `layers._piecewise_patch`, `_link`, `_piecewise_layers` about 80, `optimization/piecewise.py` 84). On the flat route `_piecewise.py` and the three `layers` helpers are dead; `PiecewiseOptions` stays.

## Model size (variables / constraints / non-zeros)

| Network | flat | v2 |
| --- | --- | --- |
| `piecewise_costs` | 24 / 40 / 77 | 22 / 39 / 74 |
| `piecewise_convex_marginal` | 3 / 8 / 11 | 2 / 7 / 9 |
| `piecewise_convex_capital` | 4 / 9 / 13 | 3 / 9 / 12 |
| `curved_costs` | 100 / 173 / 338 | 118 / 183 / 378 |
| `curved_ports` | 124 / 192 / 386 | 116 / 184 / 370 |
| `curved_primary` | 66 / 109 / 232 | 63 / 106 / 226 |
| `curved_storage` | 18 / 42 / 66 | 18 / 46 / 68 |

The flat surplus is the Load `power` with its `power_set` row (f01) and one per-unit curve variable per curved row. Flat is smaller where v2 picks the MILP for a whole component and flat picks it per entity (Fh).

## Findings

- **Fa (mathspec, values).** A link's values must be a declared parameter; an expression is refused. Reproducer: `links: {cost: [c, area]}` with `area` under `expressions:` → "values references undeclared parameter 'area'". v2 computes the cumulative cost, `x*y` and `x/y` in pandas. Done: **derived in DuckDB** (`curve_values` in `record.py`: `marginal_cost_cumulative`, `capital_cost_cumulative`, `efficiency_delivery`, `rate_delivery`, `efficiency_primary`).
- **Fb (mathspec, given).** A values parameter under `given:` was refused with the same message, though bounds read `given:`. **Fixed in mathspec** (`_validation.py`, `_piecewise.py`; three tests in `tests/test_given.py`).
- **Fc (mathspec, link dims).** A linked expression must be over every row dim: `built` over `[entity]` in an entry over `[scenario, entity]` → DimensionError "is not over ['scenario']". Done: the spec reads `paid_rating` over `[scenario, entity]`. Nothing left out.
- **Fd (mathspec, divisor).** The zero-divisor check of a link ignores the entry's `where`: link `"p / nom"` with `where: nom > 0` and a `nom` of 0 is refused. **Not fixed**; a patch is written but unapplied, because the spec no longer needs it (`power_per_unit` is a cases expression).
- **Fe (linopy, divisor).** A term over a zero that no built row reads became NaN: `p / nom <= 1` with `where: nom > 0` and `nom` missing 0 → "A constant operation produced NaN". **Fixed in linopy** (`evaluator.py`; three tests in `test_spec_builder.py`).
- **Ff (datarecord, `widened`).** `widened` added the dimension `breakpoint`, which the record schema then refused. **Fixed in datarecord** (`tools/mathspec.py`, one test).
- **Fg (mathspec, gate).** `activity` walks one relation: `at(at(on, by=a[b]), by=c[d])` → "neither a variable nor one read through a relation". A port's gate needs two (connection → entity → committable). Done: **derived in DuckDB** as relation `connection_committable` (`switched`).
- **Fh (method per entity).** Flat picks LP or MILP per entity, v2 per component. Same optimum, different size. A stated `method` moves the whole component, as in v2.
- **Fi (mathspec, sense).** The sense of a link is text, not data (f07 Fa). So a non-default `sign` is refused, as are named units, `cumulative_attr` and methods other than `lp`, `incremental`, `auto`: **left unported**, each raises `NotImplementedError`.
- **Fj (duals at a kink).** In `piecewise_convex_marginal` the load sits on a breakpoint, so the price is not unique (flat 4, v2 1). Off the kink the duals agree.
- **Fk (linopy, empty dim).** `position(breakpoint) > 0` raises on a record without curves ("has 0 coordinate(s)"), also in a condition no row reads. Done: the spec tests `shift(curve, offset=1)` instead. Not fixed; the refusal may be intended.
- **Fl (record, size).** The record stores a static curve once, but the tables repeat it per scenario and snapshot, since the curve takes the attribute's dims.

## Left out

Signs other than the default and named units (Fi); a capital cost curve inside `transmission_expansion_cost_limit`; `active`; investment periods (f10); curves that differ by scenario or snapshot (stated, not tested); the member form of `committable` has no gate (its test drops `activity`). Full `test/test_flat_entity.py`: 71 tests; one whole run gave 66 passed, the 5 that failed were fixed and rerun alone (5 passed).
