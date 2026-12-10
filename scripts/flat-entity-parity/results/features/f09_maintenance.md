# f09_maintenance

Status: **ported** for every type v2 maintains (Generator, Link, Process): event count, windows in weighted hours, starts blocked at the horizon's end, partial maintenance (`maintenance_pu`), maintenance of a chosen nominal power, and of the status of a committable unit, modular or not, fixed or extendable. The three reference networks run with hourly datetime snapshots (f03's Fa); nothing else is changed. `active` is not ported (as in all steps).

## Where it lives

A subset dimension `maintainable` (I2), with the relations `maintainable_entity` and `entity_maintainable`, as `committable`. Variables `maintenance`, `maintenance_start`, `maintenance_capacity` over `[scenario, snapshot, maintainable]`, and `maintenance_status` over `[scenario, snapshot, committable]`, where the status lives. Maintenance enters the rating chain once: `maintenance_taken` (one expression for every type) feeds `rating_available`, the rating that is on (committable) or the bound rating, less what maintenance takes off. `power_upper`, `power_lower` and the three committable rows read it; `power_upper_committable_capacity` became the same formula as `power_upper_committable` and is merged into it. The route derives `maintenance_cover` and `maintenance_start_blocked` in DuckDB (`maintenance_windows` in `record.py`, Fd).

## Parity

Run: `uv run python f09_maintenance.py` in `scripts/flat-entity-parity`. v2 = `n.optimize(include_objective_constant=False)`, baseline solver options; the constant is 0 on all. Primal = power of every type, capacities, status, `maintenance`, `maintenance_start`. "Fixed" = v2's model of the network as listed, its power, capacities, maintenance variables and status held within 1e-7 of the flat solution.

| Network | Type | Objective v2 | Objective flat | Rel. gap | Primal gap | Dual gap |
| --- | --- | --- | --- | --- | --- | --- |
| `maintenance_partial` | MILP | 5000.0 | 5000.0 | 0 | 0 | – (MILP) |
| `maintenance_extendable` | MILP | 22479.999999999905 | 22479.99999999973 | 7.8e-15 | 2.5e-12 | – |
| `maintenance_process` | MILP | 14000.0 | 14000.0 | 0 | 0 | – |
| `maintenance_mixed` (test) | MILP | 28535.0 | 28535.0 | 0 | power, capacity, status 0; timing 1 (not unique) | – |

Fixed v2 stays optimal at the stored objective: gap 0, 4.4e-12, 0, and 1.5e-9 on `maintenance_mixed` (live objective). The baseline marks `maintenance_extendable` not unique (timing); it matched anyway. `maintenance_mixed` (8 uneven snapshots) has a fixed partial Generator, a committable fixed, a fixed modular, an extendable modular and an extendable big-M committable unit, an extendable unit with two events and `p_nom_min`, a Link and a Process. Test `test_maintenance_matches_optimize` checks it, and its linearized build without the modular units: objective, and rows and terms of each of the ten maintenance rows against v2's.

## Lines

PyPSA `git diff --numstat 33516c50^..33516c50`: flat YAML `flat.yaml` +205 / −18; flat Python `record.py` +78 / −9; tests +146 / −0. datarecord, linopy, mathspec 0. Workspace: `f09_maintenance.py` 109.

v2 lines this feature needs: YAML `traits/maintenance.yaml` 262 (all ported but the activity mask) and the `available_share`/`NOM_ext_available` reads of `traits/rating.yaml` (4 rows) and `traits/commitment.yaml` (6 rows); Python `_maintenance.py` 84. Dead on the flat route: all of `_maintenance.py` (`_maintenance_windows`, `_maintenance_cover`, `_maintenance_start_blocked`, `_maintainable`, `_maintenance_duration`).

## Model size (variables / constraints / non-zeros), flat vs v2

`maintenance_partial` 50/72/130 vs 40/62/110; `maintenance_extendable` 61/114/242 vs 51/104/222; `maintenance_process` 60/102/170 vs 50/92/150; `maintenance_mixed` 332/546/1233 vs 324/540/1219. The surplus is the Load `power` and its `power_set` row (f01). Each maintenance row family has v2's row and term count.

## Findings

- **Fa (mathspec, cases with an expression comparison).** Any pair of cases is refused when one `when` compares an expression, even where the two are disjoint by another atom. Reproducer: dimension `u`, parameters `a`, `b`, expression `big = a + b`, expression `e` with cases `x: big > 1 AND a > 0`, `y: a < 0` → "cases 'x' and 'y' cannot be told apart before the data arrives: it compares expressions". `modular` (`nominal_module > 0`) is such a comparison, so `maintenance_taken` cannot be three cases (chosen power, status, share). Done in the spec without a trick: one sum, since `maintenance_capacity` and `maintenance_status` are zero where they are not declared, plus a one-case expression `maintained_rating` (a one-case `cases` pairs nothing).
- **Fb (mathspec, divisor guard through `at`).** `when: at(d > 0, by=v_u[u])` does not guard `at(a / d, by=v_u[u])` ("the divisor contains 'd' … guard the quotient with a where such as d > 0"). As f06's Fd, one level further. Done: `maintenance_modules` is over `[scenario, entity]`, guarded by `p_nom_mod > 0 AND p_nom_extendable`, and read through `at`.
- **Fc (v2: ramp rows do not see maintenance).** v2's ramp rows read `NOM_committed * status`, not `status_available`. So `rating_on` (ramping) stays without maintenance, for parity. Open decision: if ramping should see maintenance, `ramp_*` would read `rating_available`; v2 would change too.
- **Fd (route data, windows in weighted hours).** An event covers snapshots until `snapshot_weighting_generators` reach `maintenance_duration` (v2's `1 - 1e-6` tolerance kept). The covering set varies by start with uneven weightings; mathspec has no forward window, and `sum_back` with a per-snapshot window was not tried. Done: `maintenance_windows` (DuckDB, about 60 lines) derives `maintenance_cover` (key `scenario, maintainable, start, covered`) and `maintenance_start_blocked`, a plain function of the record.
- **Fe (what is shared).** No maintenance row names a type. v2's two triples of status rows (`maint-status-*` for a fixed non-modular unit, `maint-modstatus-*` for a modular one) are one triple: `maintenance_modules` is 1 for a non-modular unit, so the rows coincide.
- **Ff (record).** `maintainable` is over `[scenario, entity]`; the subset holds an entity maintainable in any scenario, as v2. `_flagged` now returns distinct labels in order (also for `committable`).
- **Fg.** v2's assumption "one event fits the horizon" is dropped: "events > 0" and "all events fit" imply it.

## Left out

Full `test/test_flat_entity.py`: 73 passed (22 min); a last refactor of the empty-table path in `maintenance_windows` was rerun with the maintenance and source tests only (5 passed). Before this step the file gave 71 passed on f08's commit.


The activity mask (`active`, build years): f10. Scenarios with different maintenance data are stated, not tested. An infinite fixed rating that is maintained is stated (takes nothing off, as v2), not tested.
