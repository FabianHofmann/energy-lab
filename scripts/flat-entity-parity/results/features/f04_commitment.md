# f04_commitment

Status: **ported** for units that are not modular: `start_up`, `shut_down`, their costs and `stand_by_cost`, minimum up and down times, `up_time_before`, `down_time_before`, and the linearized unit commitment. One set of rows covers Generators, Links and Processes. No reference network runs as it is listed: all three have integer snapshots (Ff), and `unit_commitment` has ramp limits (f05). Modular commitment is left to f06.

## Parity

Run: `uv run python f04_commitment.py` in `scripts/flat-entity-parity`. v2 = `n.optimize(include_objective_constant=False)` with the baseline's solver options; the constant is 0 on all three. Primal = power, `status`, `start_up`, `shut_down`.

| Network | Type | Objective v2 | Objective flat | Rel. gap | Primal gap | Dual gap |
| --- | --- | --- | --- | --- | --- | --- |
| `unit_commitment` (reference, stored baseline) | MILP | 762500.0 | refused (Ff); no ramp rows (f05) | – | – | – |
| `unit_commitment`, datetime snapshots, no ramp limits (live) | MILP | 712500.0 | 712500.0 | 0 | 0 | – |
| `unit_commitment_link`, datetime snapshots (live) | MILP | 267333.0 | 267333.0 | 0 | 0; `shut_down` 1 (not unique, Fe) | – |
| `unit_commitment_link` as listed, v2 fixed to the flat solution | MILP | 267333.0 | – | 0 | – | – |
| `unit_commitment_linearized`, datetime snapshots (live) | LP | 1241250.0 | 1241250.0 | 0 | 22.5 (not unique) | 98 (not unique) |
| `unit_commitment_linearized` as listed, v2 fixed to the flat solution | LP | 1241249.998327501 | – | 1.3e-9 | – | – |

The datetime variants only relabel the snapshots, so the v2 objectives of the last two networks equal the stored ones. The reduced `unit_commitment` sets `ramp_limit_up`, `ramp_limit_down`, `ramp_limit_start_up` and `ramp_limit_shut_down` of `coal` to NaN and changes nothing else. The "fixed" rows hold v2's `p`, `status`, `start_up` and `shut_down` of the reference as listed within 1e-7 of the flat values: v2 stays feasible and reaches the stored objective (the 1.3e-9 is the band). The baseline flags the linearized primal and dual as not unique. Tests: `commitment` (8 uneven snapshots; a Generator, a Link and a Process that come in on, off, or with up time left; a time-varying `start_up_cost`; `stand_by_cost`; a `min_up_time` longer than the horizon), `commitment_extendable` (adds a committable extendable unit with a start-up cost), and the linearized build of `commitment` and of `commitment_ramped` (ramp rates and a `p_init`). The MILPs match in objective, power, `status`, `start_up` and `shut_down`; the LPs in objective and in the row count of each tightening row.

## Lines (`git diff --numstat ac6d4302^..ac6d4302`, added / removed)

flat YAML +251 / −3 (`flat.yaml` +114 / −3, new `linearized_uc.yaml` 137); flat Python (`record.py`) +56 / −8; tests +177 / −10; datarecord, linopy, mathspec 0. Workspace: `f04_commitment.py` 118.

v2 lines this feature needs. YAML: `traits/commitment.yaml` 390: variables, `previous_status`, the cost, transitions and time rows, about 150 lines, are ported; the big-M rows (about 45) were ported in f00; modules (about 110) and the piecewise cost (about 55) are not. `linearized_uc/traits/commitment.yaml` 97: ported, except the curve entry and the two assumptions on curves and modules; the other three `linearized_uc` files (39 lines) only patch curves. `traits/ramping.yaml` 313: the four rates and `previous_p`, about 50 lines, are ported into the patch. Python: `_commitment.py` 120. Dead on the flat route: `_history`, `_brought_in`, `_status_initial` (the spec states them, Fc) and `_min_time` (`windows()`, Fb); `_big_m` and `_p_min_pu_nonneg` since f00. Still alive: `_modules_installed` (f06), and `_solved_before` and the solved part of `_p_init`, which serve a rolling horizon.

## Model size (variables / constraints / non-zeros)

| Network | flat | v2 |
| --- | --- | --- |
| `unit_commitment`, no ramp limits | 60 / 90 / 213 | 54 / 120 / 237 |
| `unit_commitment_link` | 28 / 48 / 91 | 24 / 56 / 95 |
| `unit_commitment_linearized` | 6440 / 13360 / 41305 | 6400 / 18120 / 46025 |

`start_up` and `shut_down` are binary, or bounded by 1 in the linearized patch. v2 declares integers and adds three `*-p-fixed-upper` rows per unit and snapshot, 4800 on the linearized network. The flat model has a `power` and a `power_set` row per Load (f01).

## Findings

- **Fa (mathspec, window on a subset dimension).** `sum_back(window=)` takes only the name of a parameter over the operand's dims. With `start_up` over `[snapshot, committable]`, `min_up_time` over `[entity]` and the relation `committable_entity`, `sum_back(start_up, along=snapshot, window=min_up_time)` is refused ("varies over ['entity'], which the expression does not carry"), and `window=at(min_up_time, by=committable_entity[entity])` too ("takes a number or the name of an integer parameter"). What loads goes through the full `entity` grid and back: `at(sum_back(sum(start_up, over=committable, by=committable_entity[entity]), along=snapshot, window=min_up_time), by=committable_entity[entity])`. It matched v2 on the three reference networks before Fb replaced it.
- **Fb (linopy, a window longer than the axis).** linopy refuses it on purpose (`test_spec_operators.py:299`), and the spec cannot clip it. Reproducer: dimensions `t` (int, ordered, 3 labels) and `unit`; `min_up: {dims: [unit], dtype: int}` = 5; the constraint `sum_back(start, along=t, window=min_up) <= on` raises `SpecDataError: a trailing sum over 't' asks for a window of 5 position(s) where 't' holds 3`. v2 clips in Python (`_min_time`). Done: route-derived data. `windows()` in `record.py` (DuckDB, 27 lines) gives `up_time_window` and `down_time_window` over `[scenario, committable]`: the minimum time, at most the number of snapshots. This also avoids Fa's detour. Open decision: mathspec says a window without `wrap` "stops short" at the start of the axis; if linopy did so for a long window too, both parameters and `windows()` would go.
- **Fc (mathspec, `position` against data).** `position(snapshot)` compares only against a literal integer and is no value: `position(snapshot) < min_up_time` raises "is compared against a value that is not a literal integer", and `up_time_before + position(snapshot)` raises "Unknown operator 'position'". So the up or down time a unit brings into the horizon is not expressible. Done: the route adds one parameter, `snapshot_position` over `snapshot` (one Arrow column, no DuckDB). The spec then states the rest: `came_in_on: down_time_before == 0 AND up_time_before > 0`, `held_on: came_in_on AND up_time_before + snapshot_position < min_up_time`, `held_off` likewise. These three conditions replace v2's lag arrays (`_history`, `_brought_in`, `_status_initial`, about 45 lines of Python).
- **Fd (build option = spec choice).** `linearized_unit_commitment` reaches the flat build as a patch: `flat(linearized_unit_commitment=True)` returns `mathspec.override(flat.yaml, [linearized_uc.yaml])`, and `build_model(record, spec)` takes it. No data and no pandas. A parameter cannot do it: the relaxation changes a variable's `domain`, which mathspec holds as a literal (`VariableDomain`). An option that only switches rows on could be a scalar parameter in a `where:`; this one needs none. Inferred for later steps: a piecewise method (f08) is a spec choice of the same kind; investment periods (f10) are data.
- **Fe (baseline).** `unit_commitment_link` is stored as `unique: true`, but `Link-shut_down` is free: the Link has no `shut_down_cost`, and only `shut_down >= previous_status - status` bounds it. The flat solve returns 1 in three snapshots, v2 returns 0; all else is equal.
- **Ff (record).** Integer snapshots on all three networks (f03's Fa). The live variants relabel them as hourly datetimes.
- **Fg (what is shared).** No commitment row names a component type: the record names `p_nom`, `p_max_pu`, `p_min_pu` and every commitment attribute alike on a Generator, a Link and a Process.
- **Fh (ramp parts, the split with f05).** The four tightening rows of the linearized patch read `ramp_limit_up`, `ramp_limit_down`, `ramp_limit_start_up`, `ramp_limit_shut_down` and `p_init`, so the patch holds the four rate expressions and `previous_power`. They are checked against v2 with its `*-p-ramp_limit_*` rows removed (`commitment_ramped`). The ramp rows themselves are f05, which should move these expressions into `flat.yaml`.

## Left out

Modular commitment (`p_nom_mod`: `modules`, `*-com-mod-*`, `*-NOM-variable-upper`): f06. Ramp rows of committable units, with their big-M forms: f05. The status gate of a piecewise cost and the two curve assumptions of the linearized patch: f08. `active` and late opening. A status solved in an earlier window (rolling horizon): the record holds no solved status as input. Period weighting of start and stop costs: f10. Scenarios with different commitment data are not tested.
