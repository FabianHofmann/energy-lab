# flat-entity-record

Status: answered

Issue: #22

## In short

- **The question.** Can one flat spec over one `entity` dimension, fed only
  from a datarecord `WorkingRecord`, reproduce `n.optimize()` with no rename
  layer? What does it cost in memory?
- **Yes.** The flat build reads only the record and matches `n.optimize()`
  on three networks, an LP and a MILP among them. Its variables carry the
  spec's names: `power`, `power_capacity`, `energy_capacity`, `status`.
- **The record and the spec meet through a checked contract.** datarecord
  turns the record's schema into a mathspec fragment, and `mathspec.merge`
  refuses a spec that reads the data differently. The contract found a
  real error in the record schema, now fixed (F34).
- **No pandas between record and linopy.** `settle`, `default_by` and the
  curve split run in DuckDB and hand linopy Arrow tables.
- **Subset dimensions are needed.** A variable masked over the full
  `entity` grid costs about 20 B per grid cell, whatever share of entities
  has it. Over a subset dimension it costs 35× less at 10k entities (I2).
- **Next.** Land mathspec#1025 and its linopy pair (PyPSA/linopy#1142).
  Decide D23.

## Question

Can one flat spec, fed only from a datarecord working record, reproduce
today's `n.optimize()` without the rename layer, and at what memory cost?

## Branches

| Repository | Branch | Base | Why it changes |
| --- | --- | --- | --- |
| mathspec | `exp/flat-entity-record` | `feat/tuple-unstack` (energy-models/mathspec#1025) | tuple dimensions and `at` spreads; `given:` dimensions and relations (D22 prototype) |
| linopy | `exp/flat-entity-record` | `claude/intelligent-edison-7g2rq4` | builds #1025; two fixes on top |
| datarecord | `exp/flat-entity-record` | `main` | `tools/mathspec.py`: fragment, tables, widened schema |
| PyPSA | `exp/flat-entity-record` | `v2` | flat build, cherry-picked from `claude/flat-entity-prototype` |

The workspace overrides PyPSA's git pins of `linopy` and `mathspec` with
`override-dependencies` (I4). The edison branch passes every linopy spec
test; linopy `master` with #1025 fails 6.

## Result

All six steps pass. Labels: **measured** means a test or run shows it;
**inferred** follows from code or a measurement.

| Step | Pass | Evidence |
| --- | --- | --- |
| 1 Contract | yes | `test_contract_refuses_a_spec_drifting_from_the_record` (4 cases), datarecord `test_merge_refuses_a_spec_that_drifts_from_the_record` |
| 2 Data route | yes | `test_sources_are_arrow_tables_built_without_pandas`: pandas constructors raise while the tables are built |
| 3 Math | yes | `test_matches_optimize`: 3-bus objective 10814.17234262126 on both, max `power` gap 0; `model_energy` 9231398738.931208 on both, gap 1.8e-12 |
| 4 Relations | yes | `test_committable_matches_optimize`: MILP 8665.854489164087 against 8665.854489164089; committable and extendable 9414.606407322657 against 9414.606407322652 |
| 5 Results | yes | `test_results_read_back[lp, milp]`: every variable and the `nodal_balance` dual read back exactly, fresh and after a write |
| 6 Memory | yes | `scripts/flat-entity-record/memory.py`, 114 runs in `results/memory.jsonl` |

### Step 1: contract

`datarecord.tools.mathspec.fragment(schema, names)` declares the record's
dimensions and the parameters the spec reads, with dims and dtype. The flat
spec lists them under `given:`. `mathspec.merge` refuses every drift tried:
other dims, other dtype, a `str` snapshot.

- **[F34] The `p_nom_set` refusal is right; the record schema is wrong
  (measured).** The record declares `p_nom_set`, `s_nom_set` and `e_nom_set`
  over `scenario`. PyPSA's checks treat them as scenario-invariant
  (`pypsa/optimization/spec/checks.py:67`). `_SCENARIO_INVARIANT` in
  datarecord `tools/pypsa.py:137` and its copy in PyPSA's
  `network/io/datarecord/schema.py:122` lacked them. Both now list them
  (D21). The spec reads them over `entity` alone, and a read over
  `scenario` is refused.
- **[F51] More invariants are missing (measured).** Both copies still lack
  `v_nom`, `x_pu_eff`, `r_pu_eff` and `(cyclic_)delay`, which PyPSA's
  `RE_INVARIANT_ATTRS` holds (`pypsa/constants.py:26`).
- **[F35] A dtype refusal says "Restate the dims" (measured).** The message
  comes from `_fits` in mathspec `_composition.py:592`. Fragments passed as
  mappings are named only `#1` and `#2`.
- **[F39] `given:` cannot read dimensions or relations (measured).** The
  spec restates them, down to the record's 9 component types.
- **[F41] A `given` entry cannot state `missing:` (measured).** The schema
  default decides, so `p_nom` reads 0 for a Load. Which types a bound
  applies to is a spec condition (`power_rated`), not PyPSA's registry.
- **[F42] The full schema is not one fragment (measured).** The attribute
  `sub_network` clashes with the dimension `sub_network`, so the fragment
  covers only the names the spec reads.

### Step 2: data route

`datarecord.tools.mathspec.tables(record, program)` settles each key with
`settle`, adds default rows from `default_by` where they differ from the
spec's `missing:`, and splits curves off. Every value is a `pa.Table`.
linopy converts tables to pandas coordinates inside itself.

- **[F36] `connection` needs no integer labels (measured).** With #1025 the
  tuple dimension passes through as member columns `entity` and `port`.
  linopy needed one fix: a dimension's labels from a one-column table.
- **[F40] A deterministic record has an empty `scenario` axis (measured).**
  The record declares 142 of 156 attributes over `scenario`, so their NULL
  rows would settle onto nothing. `as_one_scenario` stages a scenario
  `base` of weight 1.
- **[F43] `WorkingRecord.set` cannot stage a curve (measured).** It refuses
  the `breakpoint` column (`mutable.py:981`).
- **[F44] Tables from a record are slow (measured).** 5.4 s on the 3-bus
  network, down from 10.7 s once `flags()` is called once: it rebuilds the
  owner map on every call. The rest is about 75 ms per DuckDB query
  (inferred).
- **[F64] The default fill copies unmerged work (measured).** About 70–80 %
  of `tables()`'s fill (`_filled`, `_defaults`) repeats `_fill` of the open
  energy-models/datarecord#145, written against an older `main`. On `main`
  the reader fills defaults (`data-model.md:180`); three readers now do it
  apart: PR 145, `tables()` and the PyPSA tool's `_resolved`.
- **[F65] The engine can fill every default (inferred).** linopy already
  applies a plain `missing:` at build (`attach.py:1178`), and `fragment`
  already writes the schema's plain `default` there. Only `default_by` and
  curves fall back to `absent`, so `tables()` adds their rows itself.
  energy-models/mathspec#1008 lets `missing:` read per category
  (`{by, fill, otherwise}`). Once linopy reads it, `fragment` writes
  `default_by` as `missing:` and `tables()` stops filling. The tables keep
  only stored rows. Unchecked: whether `missing:` covers curves.

### Step 3: math

One `power_upper` and one `power_lower` bound every type. `power_capacity`
is an expression: the extendable variable, `energy_capacity / max_hours` for
a Store, or `p_nom`. `v2`'s Store carries `max_hours`. The 3-bus model has
63 variables and 132 constraints, against 69 and 153.

- **[F37] `Store-p_store` has no counterpart (measured).** A store has one
  signed `power`.
- **[F38] `model_energy` has several optima (measured).** Wind and solar
  both cost 0. The test adds tie-breaking costs of 0.001–0.02.

### Step 4: relations

The record route builds `committable` from the entities whose `committable`
is true, with relations `committable_entity` and `entity_committable`
(PyPSA `flat/record.py:72`). `status[scenario, snapshot, committable]`
meets `power` through `at(power, by=committable_entity[entity])`.

- **[F47] The #1025 member form also works, but the record cannot hold its
  reverse relation (measured).** datarecord refuses a property that refers
  to a member dimension (`schema/schema.py:315`), and D25 keeps it so.
  The relation form is the one to use.
- **[F48] One namespace for all names (measured).** The dimension
  `committable` collides with the parameter `committable`.
- **[F53] Extendable and committable works with v2's big-M rows
  (measured).** The rows copy v2's `com_ext` constraints.
  `test_big_m_is_the_one_optimize_uses` checks that M equals PyPSA's for
  `p_nom_max` ∈ {inf, 80} × `committable_big_m` ∈ {None, 500}. In the test
  network the unit switches off in 2 of 6 snapshots and a big-M row binds.
  Flat and `n.optimize()` agree on status, `power_capacity` (91.6476) and
  `power` (largest gap 7e-14).
- **[F52] linopy refuses a `given:` entry at build time (measured).** The
  route-derived `committable_big_m` and `p_min_pu_nonneg` are therefore
  spec parameters, computed in DuckDB by `committed()`
  (`flat/record.py:112`).
- **[F54] The big-M fallback sums `p_set` over all scenarios (inferred).**
  Flat and v2 agree, but this may be wrong for stochastic networks.

### Step 5: results

- **[F49] The result schema is generated from the program (measured).**
  `datarecord.tools.mathspec.widened` adds the program's dimensions,
  relations, and one float attribute per variable and constraint over its
  own dims. A result replaces a same-named attribute only if it holds no
  rows. PyPSA's empty `status` over `entity` becomes `status` over
  `committable` (D23).
- **[F50] A MILP has no duals (measured).** `set_results` writes none.

### Step 6: memory (I2)

T = 8760, median of 3 fresh processes, linopy `18db018b`, mathspec
`d3a141c5`. Form A masks `status[snapshot, entity]` with `where:`; form B
declares `status[snapshot, committable]`. "+link" adds a full
`power[snapshot, entity]` and a constraint joining the two.

| N | share | A held MiB | B held MiB | A+link held | B+link held | A build s | B build s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1000 | 1 % | 215 | 5.4 | 488 | 149 | 0.83 | 0.03 |
| 1000 | 10 % | 245 | 46 | 572 | 258 | 0.86 | 0.11 |
| 5000 | 1 % | 856 | 25 | 2217 | 741 | 3.9 | 0.07 |
| 5000 | 10 % | 943 | 174 | 2384 | 1038 | 4.4 | 0.43 |
| 10000 | 1 % | 1708 | 49 | 4431 | 1480 | 8.8 | 0.12 |
| 10000 | 10 % | 1883 | 347 | 4765 | 2066 | 10.7 | 1.0 |

Peak RSS is about twice the held RSS for A and 1.2–1.7× for B; the jsonl
holds both.

- Form A costs about 20 B held per grid cell, whatever the share; its
  constraint keeps one CSR row per grid cell (measured).
- **[F33] A two-variable objective peaks high (measured).** At 10k entities
  "+link" peaks about 1.7 GiB above `power` and B alone, freed after the
  build. The cause is not `at`: dropping the link constraint changes the peak
  by less than 5 MiB. The spec objective `sum(status) + sum(power)` peaks at
  4561 MiB against 2873 MiB for `sum(power)` alone; plain linopy
  `x.sum() + y.sum()` does not (PyPSA/linopy#1228).
- `from_spec` builds sparse models only, so a dense store cannot be compared.

### D22 prototype: `given:` dimensions and relations

mathspec `f2edb8a5` lets `given:` list dimensions and relations. `merge`
folds each into the fragment that declares it and refuses any written
field that differs. Today's `flat.yaml` still passes all 22 flat tests on
it.

- **[F60] Before, `given:` refused them (measured).** `GivenSpec` was a
  closed model with five kinds.
- **[F61] A label check moves to merge (measured).** A spec alone checks
  a label only against a `one_of` it lists. With `ctype` given, a typo
  such as `'Stor'` is refused by the merged spec: "'Stor' is not a label
  of 'ctype'".
- **[F62] `ordered: true` must fold (measured).** The record declares
  `snapshot` without order; the spec adds it.
- **[F63] `flat.yaml` keeps its length (measured).** 224 lines before and
  after; 11 move under `given:`. It no longer restates the 9 component
  types, five dtypes, or `missing: absent` on two relations. It keeps
  what its math reads: `port: {dtype: int}`, `connection: {over: [entity,
  port]}`, `snapshot: {ordered: true}`. The merged spec is identical.
- **[I11] `merge` compares relation fields by spelling (measured).**
  `key: entity` against `key: [entity]` is refused.

## Follow-ups

Upstream PRs in landing order, each with the pins it bumps:

1. `mathspec`: land the #1025 stack (#1012 → #1013 → #1014 → #1025).
   Name the dtype in the `_fits` refusal (F35). `f2edb8a5`: `given:`
   dimensions and relations (D22, energy-models/mathspec#1085).
2. `linopy`: land PyPSA/linopy#1142, which now holds `ac33847d` (a
   dimension from a one-column table) and `61a89dba` (an empty str
   dimension meets an empty relation, I5). Bumps the `mathspec` pin.
3. `datarecord`: `3abee3a7` (import `NAME` from `mathspec._grammar`, I3);
   `63fb3a42` and `5c432dce` (`tools/mathspec.py`: `fragment`, `tables`,
   `widened`), merged with the spec-to-schema direction of PR 145;
   `2ccd10f6` (`*_nom_set` scenario-invariant, D21). Bumps the `mathspec`
   pin.
   After energy-models/mathspec#1008 and its linopy support: `fragment`
   writes `default_by` as `missing: {by, fill, otherwise}`, and `tables()`
   drops its default fill (D27, F65). DEP 32
   (energy-models/datarecord#111) takes the same form.
4. `pypsa`: the flat build on `v2` (`baf14f3e`, `6059f409`, `9cb4eb82`,
   `905dfae1`, `6b23a0f9`) and `f13d6301` (`*_nom_set` scenario-invariant,
   D21). Bumps the `linopy` and `mathspec` pins.

Issues opened:

- PyPSA/linopy#1228: a spec objective over two variables peaks high (F33).
- energy-models/datarecord#200: `WorkingRecord.flags()` rebuilds the owner
  map per call, 0.148 s against 0.007 s for `Record.flags()` (F44).
- energy-models/datarecord#201: `WorkingRecord.set` refuses curves (F43).
- energy-models/datarecord#202: should a deterministic record's empty
  `scenario` axis swallow rows NULL in `scenario`? (F40)
- energy-models/datarecord#203: writing a record staged on another
  workspace fails (I6).
- energy-models/datarecord#204: the scenario-invariant lists lack
  `v_nom`, `x_pu_eff`, `r_pu_eff` and `(cyclic_)delay`, in datarecord and
  in PyPSA's copy (F51).
- energy-models/mathspec#1082: `merge` compares relation fields by
  spelling (I11).
- Already covered: the PyPSA tool fails against PyPSA `v2` (U1), by the
  open PR energy-models/datarecord#193.

## Decisions

- **D21, decided: fix the schema.** `*_nom_set` are scenario-invariant in
  both copies (`2ccd10f6`, `f13d6301`).
- **D22, decided: yes.** The prototype removes every value the spec
  restates from the record and keeps the label check, at merge (F61,
  F63). It saves no lines. Proposed in energy-models/mathspec#1085.
- **D23, open.** Generate result schemas from the program (F49), or declare
  them in the PyPSA record schema. Recommended: generate. Results are
  named after the variables (D19, D20), so the program is their one source.
  The cost is that a record's schema depends on the program.
- **D24, decided: big-M as in PyPSA.** Done (F53).
- **D25, decided: no.** Properties may not refer to member dimensions; it
  would not fit linopy and mathspec. The relation form stays the only form
  for subset dimensions (F47).
- **D26, deferred.** `settle(..., default=...)` for readers outside
  mathspec (F64). Not proposed for now.
- **D27, decided: the engine fills.** On the linopy route a default is the
  declaring fragment's `missing:`, not rows the record adds (F65). One rule,
  in the spec. `given:` needs nothing: the record fragment declares the
  parameter, so its `missing:` reaches the merged spec as is.
