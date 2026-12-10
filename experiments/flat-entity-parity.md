# flat-entity-parity

Status: answered

Issue: #26

## In short

- **Coverage: 10 of 11 features, and half of the 11th.** Each ported
  feature matches `n.optimize()` on its reference networks or close
  variants, to 1.2e-14 relative or better. Some leave parts out. Investment
  periods are blocked: a multi-period record declares `snapshot` over
  `{period, timestep}`, and mathspec does not order such a dimension [F44].
- **Lines: flat saves about 30 %.** For the same coverage, the flat route
  needs 0.71 times v2's lines, in YAML and in Python (measured). The saving
  does not grow with coverage: it settles at about 0.7 after two features.
- **Memory and time: flat loses.** On the scaled proxy network at
  37 × 8760, flat peaks at 8.6 GiB against 3.1 GiB and takes 43.2 s against
  7.5 s. Flat does not fit 128 × 8760 or 512 × 2190 under 11 GiB; v2 does.
- **The cost sits in the route, not in the math.** Kept named expressions,
  static tables repeated per snapshot, dense allocation and a fixed cost per
  record query explain the gap. Each has a fix upstream. Only two fixes
  were measured, and they do not close the build-time gap alone.
- **Silent wrong answers are the main risk.** The flat route ignores
  `cycles_max` and `marginal_cost_quadratic` without an error. `contract`
  must refuse every non-default attribute the spec does not read [F54].

## Question

Can one flat spec over `entity`, fed from a v2 `WorkingRecord`, cover
everything `n.optimize()` on PyPSA `v2` builds? How many lines, how much
memory and how much build time does that cost or save, feature by feature?
Out of scope: MGA, rolling horizon, flow-based rows, docs. Builds on
`flat-entity-record` (#22).

## Branches

| Repository | Branch | Base | Why it changes |
| --- | --- | --- | --- |
| mathspec | `exp/flat-entity-parity` | `main` `581b59cc` | `9a9ac290`: a curve reads `given` breakpoint tables [F31] |
| linopy | `exp/flat-entity-parity` | `master` `f05b126f` | `96312732` [F23], `3a6f4b53` [F32] |
| datarecord | `exp/flat-entity-parity` | `main` `1b4066fa` | the predecessor's `tools/mathspec.py`; `0201a99e` [F9], `8da6aebd` [F33] |
| PyPSA | `exp/flat-entity-parity` | `v2` `89e99e6a` | the predecessor's flat build, one commit per feature; `85243904` [U2] |

The workspace branch is `claude/flat-entity-parity-u91q2r`, not
`exp/flat-entity-parity` as AGENTS.md asks [C1]. Scripts and results are in
`scripts/flat-entity-parity/` on that branch.

## Method

- **Baseline.** `n.optimize()` on 35 reference networks (26 LP, 9 MILP),
  three per feature and five core, with primals, duals and a uniqueness
  probe. 22 have a unique primal.
- **Parity.** Objective to 1e-6 relative, unique primals equal, the record
  as the only input, no pandas, no rename, no per-type copy of a formula.
  A non-unique optimum passes when v2's model, fixed to the flat solution,
  stays optimal. Per feature: `results/features/f01…f11_*.md`.
- **Lines.** `results/lines.md`, from git objects, without blank lines,
  comments and docstrings. "Ported part" counts the v2 lines the ported
  parts need.
- **Memory and time.** `results/measure.md`, `results/build_profile.md`:
  fresh process per run, median of 3, killed above 11 GiB. The network is a
  scaled proxy network, not PyPSA-Eur, and full sizes are built, not solved
  [D1]. 512 nodes run at 2190 snapshots [D2]. Proxy parity at 37 × 168:
  objective gap 1.5e-15.
- **v2 tests.** A pytest plugin swaps the flat route in behind
  `n.optimize()` and runs 15 of v2's test files (`results/v2_tests.md`).

## Result

### Lines, memory and build time, flat against v2

v2's ported part is an estimate for f02 and f04 to f09 (YAML) and for f03,
f05 and f08 (Python); the rest is counted. Memory and time exist only for
the whole route: the scaled proxy network has no commitment, maintenance
or curves, so no feature can be measured alone.

| Feature | Ported | flat YAML lines | flat Python lines | v2 YAML lines (ported part) | v2 Python lines (ported part) | lines flat / v2 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| setup (core, from #22) | yes | 278 | 213 | 491 | – | – |
| f01 passive branches, KVL | part | 105 | 108 | 155 | 63 | 0.98 |
| f02 StorageUnit | yes | 136 | 7 | 273 | 3 | 0.52 |
| f03 multiport Link, Process | yes | 40 | 53 | 68 | 108 | 0.53 |
| f04 commitment | yes | 239 | 34 | 225 | 32 | 1.06 |
| f05 ramping | yes | 82 | 0 | 192 | 4 | 0.42 |
| f06 capacity, modules | yes | 110 | 0 | 245 | 17 | 0.42 |
| f07 global constraints | yes | 172 | 91 | 237 | 174 | 0.64 |
| f08 piecewise | yes | 328 | 96 | 372 | 175 | 0.78 |
| f09 maintenance | yes | 187 | 60 | 244 | 58 | 0.82 |
| f10 scenarios | yes | 75 | 11 | 79 | 12 | 0.95 |
| f10 investment periods | no | 0 | 0 | – | – | – |
| f11 groups, overrides | yes | 0 | 78 | 0 | 170 or more | 0.46 or less |
| **f01–f10** | | **1474** | **460** | **2090** | **646** | **0.71** |

f11 is outside the total: its flat lines are raw (82 added, 4 removed),
and its v2 side counts only `spec/groups.py`. v2 in whole, in the f01–f10
files, has 2635 YAML and 928 Python lines.

| Whole route, scaled proxy network 37 × 8760 | flat | v2 | flat / v2 |
| --- | ---: | ---: | ---: |
| peak memory, GiB | 8.57 | 3.08 | 2.78 |
| held memory, GiB | 5.94 | 2.41 | 2.46 |
| total time, s (flat: write 6.5, read 17.8, build 18.8) | 43.2 | 7.5 | 5.76 |
| build time only, s | 18.8 | 7.5 | 2.51 |
| variables, millions | 8.04 | 8.37 | 0.96 |
| constraints, millions | 15.6 | 17.2 | 0.91 |

At 128 × 8760 and 512 × 2190, flat is killed in `Model.from_spec`; v2
peaks at 9.75 and 9.76 GiB. At 512 × 8760 both are killed.

### Does the saving grow with coverage?

No. The running ratio of flat to v2 lines is 0.98 after f01 and 0.72 after
f02. It then stays between 0.66 and 0.78 and ends at 0.71 (measured). The
saving depends on the feature:

- **Large** for ramping and capacity (0.42), storage (0.52) and multiport
  (0.53). Here one formula covers all types (inferred from the specs).
- **Small** for passive branches (0.98), scenarios (0.95), maintenance
  (0.82) and piecewise (0.78). **Negative** for commitment (1.06).
- **A fixed tax.** 81 lines of `flat.yaml` only join per-type record names
  such as `p_nom` and `s_nom`, because the spec may not rename, and `given`
  takes no alias [F22]. A `given` alias, or one name per quantity in the
  record, removes them.

Outside the feature rows, v2 machinery becomes unused (measured: the flat
route imports only `PiecewiseOptions` from `pypsa.optimization`): `spec/`
`sources.py` 386, `layers.py` 280, `groups.py` 170, `render.py` 139,
`naming.py` 108, `build.py` 88, `symbols.yaml` 311; `_multiport.py` 108,
`_piecewise.py` 75, `_maintenance.py` 58, and parts of the other `_*.py`.
`checks.py` (196) and `scaling.py` (141) are not called, but no counterpart
was verified for each check. The flat route adds datarecord
`tools/mathspec.py` (280 lines); linopy `spec/` serves both routes [C4].

### Where the memory and time go

From `results/build_profile.md`, 37 × 8760, on a slower machine (v2 11.3 s,
flat 30.3 s; ratio 2.7 against 2.5 above).

| Cause | build s lost | how known | where the fix goes |
| --- | ---: | --- | --- |
| named expressions kept [F50]; 2.9 of 5.9 GiB held | 10.7 | measured | PyPSA `flat/build.py`: `expressions=False`, as v2 does |
| static tables repeated per snapshot [F52] | 3.5 | measured | record schema and `flat.yaml`, or linopy `attach` broadcasts |
| one row spans every type; per-case blocks merged | 2.8 | inferred | linopy `spec/terms.py`: build each case over its own rows |
| dense allocation over masked entities [F51] | 2.4 | inferred | linopy `spec/builder.py`, or subset dims in `flat.yaml` |

- With both measured fixes, flat builds in 16.2 s against v2's 11.3 s. The
  inferred causes cover the rest (inferred, not measured). With
  `expressions=False`, flat peaks at 6.1 GiB and holds 3.6 GiB (one run).
- F52 in numbers: at 128 × 8760, six tables hold 25.9 million rows for 2956
  distinct values, 81 % of the 1303 MiB of Arrow data.
- **Reading the record [F53].** `tables()` takes 13.5 to 17.4 s up to
  512 × 2190, whatever the data size. A fixed cost of about 0.14 s per
  query dominates: 12 s over 87 parameter queries. A query on the
  `WorkingRecord` takes 0.33 s, on the plain record 0.03 s (one bench).
- **Writing the record** takes 6.5 s at 37 nodes and 10.6 s at 512 × 8760.
  Most goes to the checks of `Store.write` and to
  `WorkingRecord.__init__`; DuckDB spends 2.3 s binding 4936 relations.
- Two causes follow from the flat shape: one row over every type, and
  masks over every entity. Their fixes sit in the engine or the spec's
  dimensions, not in the math (inferred).

### What the flat form could not express

Each reason is a measured refusal with a reproducer in the feature file,
unless marked.

| Left out | Why | Feature |
| --- | --- | --- |
| investment periods, `active`, annuity, per-period cycling | mathspec refuses `ordered: true` on a dimension with members, so the multi-period record cannot be read (F44); see [D6] | f10 |
| members of a group with keys | a sum cannot group by two relations of one key [F45]; the record holds no `entity.<group>` [F46]; derived by the route | f11 |
| stored overrides | they name v2 entries; now refused [F49] | f11 |
| piecewise `sign`, named units, other methods | a row's sense is text, not data [F27] | f08 |
| typed lines and transformers | the record lacks the standard line types [F4] | f01 |
| losses, security rows, variable phase shift | need more route data; not tried | f01 |
| split Store, `cycles_max` | not ported; split Store refused, `cycles_max` ignored (F54) | f02 |
| ramp costs | no reference network has one; not tried | f05 |

The route derives in DuckDB what the spec cannot state: the cycle basis
[F3], port delays [F14], minimum-time windows clipped to the horizon
[F17] [D4], global constraint membership as sparse weights [F26], curve
values [F34], maintenance windows, a carrier taken from the bus [F29], and
group members (F46).

### v2's tests on the flat build

15 of v2's test files, 304 tests that pass on v2 (measured):

| Outcome | tests |
| --- | ---: |
| pass as they are | 46 |
| pass once snapshots are dated | 178 |
| fail, added by the flat build | 126 |
| of these: read v2 model names (by design) | 33 |
| of these: override in v2's words | 21 |
| of these: same refusal, other message | 19 |
| of these: a left-out part, refused | 35 |
| of these: wrong answer, no error | 5 |
| of these: other (v2 refusals not ported, results not mapped, solved network refused, harness) | 13 |

The record refuses integer [F12] or `now` [F5] snapshots in 194 tests. The
five wrong answers: `cycles_max` (4 tests) and `marginal_cost_quadratic`
(1; objective 4400 against 5400). A variable phase shift is also read as a
fixed one; one test fails on it, six pass because they check only bounds.
No test showed v2 wrong. The lesson is F54. `active`, `overnight_cost` and
`fom_cost` were ignored the same way and are now refused [F43].

## Findings

Codes are this experiment's own; the feature files use local labels.

- **mathspec.** [F13] `at` over a tuple key does not match the key's
  member to the operand's dim. [F15] Cases may not overlap. [F18]
  `sum_back(window=)` takes only a parameter over the operand's dims. [F19]
  `position` compares only against a literal. [F20] [F39] A pair of cases
  is refused when either `when` compares an expression, even `C` and
  `NOT C`. [F24] A variable bound takes no expression. [F25] [F40] A
  divisor guard is not traced through a named condition or through `at`.
  [F28] `missing:` takes no string [D5]. [F35] A link's zero-divisor check
  ignores the entry's `where`.
- **linopy.** [F21] Every flat model reported `MILP` (fixed, F23). [F36]
  `position(breakpoint)` raises on an empty dim. [F42] An objective over a
  masked variable without `missing: 0` is empty, with no error.
- **datarecord.** [F37] A static curve repeats per scenario and snapshot.
  [F47] A group column is renamed when another group shares its name.
- **PyPSA record.** [F41] The risk preference is dropped; the route passes
  it as a keyword.
- **Flat spec.** [F6] Per-type names cost case expressions (F22). [F8] The
  derived cycle basis is denser: 6.1 against 4.0 entries per KVL row.
  [F16] A build option, such as the linearized commitment, is a spec
  patch. [F48] An override of `power_upper` reaches every type.
- **v2.** [F30] `marginal_price` is not the dual of `nodal_balance` on
  `storage_hvdc` (gap 681). [F38] Ramp rows ignore maintenance. [U1] With
  scenarios a stored global constraint dual is 0, `consistency_check`
  crashes on a long delay, and `set_scenarios` refuses piecewise data.
  (U2) `drop(inplace=True)` in the group duals fails under pandas 3.1.2;
  fixed, but 2 failures remain in the test file.
- **Corrections.** [C2] The baseline marks `unit_commitment_link` unique,
  but its Link `shut_down` is free. [C3] Workspace commit `51daec9` has a
  co-author line.

## Follow-ups

Upstream PRs in landing order, from `exp/flat-entity-parity`:

1. `mathspec`: `9a9ac290` (F31).
2. `linopy`: `96312732` (F23), `3a6f4b53` (F32). Bumps the `mathspec` pin
   of the `spec` extra (`581b59cc`) to a commit with `9a9ac290`.
3. `datarecord`: `0201a99e` (F9), `8da6aebd` (F33), after the predecessor's
   `tools/mathspec.py`. Its `mathspec>=0.5.0a1` is a range, not a pin.
4. `pypsa`: `85243904` (U2), alone on `v2`. Then the flat route: the
   predecessor's commits up to `8cddf3d7`, then `4b6c832d`, `b8340674`,
   `3d5e9ece`, `ac6d4302`, `abeb80a0`, `7cab2caa`, `0462efa6`, `e9bbbf77`,
   `33516c50`, `1f7cc5cc`, `e13b46ba`. Bumps the `linopy` and `mathspec`
   git pins and the `datarecord` version to releases holding 1 to 3.

Issues to open, none opened yet. The first ones are proposals:

- PyPSA: `contract` refuses a non-default attribute the spec does not read
  (F54). `flat/build.py` passes `expressions=False` (F50). Static
  attributes lose `snapshot` in the record schema and `flat.yaml` (F52).
  `to_datarecord` accepts integer and `now` snapshots (F5, F12). The record
  holds line types (F4), the bus carrier (F29), the risk preference (F41)
  and group members (F46). v2 bugs (U1).
- linopy: allocate only the rows `where` admits (F51); build each case over
  its own rows; broadcast a table that lacks a declared dim (F52); clip a
  too-long window (D4); F42; F36.
- datarecord: cut the per-query cost of `WorkingRecord` and batch the write
  checks for a record from `to_datarecord` (F53); F47; F37.
- mathspec: a readable multi-period record (F44, after D6); a sum grouped
  by two relations of one key (F45); the link zero-divisor check reads
  `where` (F35); F20/F39, F18, F19, F24, F25/F40, F27, F28 (D5). For F35, a
  6-line patch to `_lowering.py` passes each curve's `where` to
  `zero_divisor_refusals`. It is unapplied and lives only in the session
  scratchpad (`/tmp/claude-0/s/952080804529/scratchpad/mathspec_divisor.patch`).

## Decisions

- **D1, D2.** As above: scaled proxy network, built only at full size;
  512 nodes at 2190 snapshots.
- **D3.** The flat objective holds no constant, since linopy refuses one;
  v2 is compared with `include_objective_constant=False`.
- **D4, D5.** The route clips the windows; the spec restates the default
  `==`. Engine changes are in the issues above.
- **D6, open.** How a multi-period record becomes readable: (1) mathspec
  orders a dimension with members; (2) the record keeps `snapshot` plain,
  with a property `period`; (3) a second spec over `[period, timestep]`.
  Recommended: (2). It needs no language change, and v2's spec already
  reads `snapshot_period`. (1) undoes three deliberate refusals in
  mathspec; (3) cannot carry a level or a ramp across periods.
- **Open.** Whether to open the issues above, and whether to open the PR
  that moves this report to `main`.
