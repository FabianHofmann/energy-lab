# Brief for a feature step of flat-entity-parity

Read `/home/user/energy-lab/AGENTS.md`, then `repos/PyPSA/CONTRIBUTING.md`.
Read the earlier report once: `git show origin/exp/flat-entity-record:experiments/flat-entity-record.md`.
Its findings are settled; do not re-test them:

- I2: a quantity most entities have goes on `entity`; one that few entities
  have goes on its own subset dimension, linked through a relation.
- D1: one `power_upper` and one `power_lower` bound every type.
- D27: the engine fills defaults through `missing:` (done: the record's
  tables hold stored rows only).
- D25: properties may not refer to member dimensions.

## Where things are

- Flat spec: `repos/PyPSA/pypsa/optimization/flat/flat.yaml`
- Route record -> Arrow tables -> `Model.from_spec`:
  `repos/PyPSA/pypsa/optimization/flat/record.py`, `build.py`
- Record side: `repos/datarecord/src/datarecord/tools/mathspec.py`
  (`fragment`, `tables`, `widened`)
- Flat tests: `repos/PyPSA/test/test_flat_entity.py`
- v2 spec to port from: `repos/PyPSA/pypsa/optimization/spec/`
- Reference networks and stored `n.optimize()` results, once present:
  `scripts/flat-entity-parity/networks.py` (`NETWORKS`, `FEATURES`),
  `scripts/flat-entity-parity/baseline.py` (`load_baseline`). If they are
  not there yet, take networks from the v2 tests and compare against a
  live `n.optimize()`.
- Run everything with `uv run` from `/home/user/energy-lab`. Branches:
  `exp/flat-entity-parity` in each repo under `repos/`, workspace branch
  `claude/flat-entity-parity-u91q2r`.

## A feature passes when

1. On every reference network of the feature, the flat build's objective
   matches `n.optimize()` to 1e-6 relative, and the primal values match
   where the optimum is unique. Compare duals of an LP where the flat
   model has the same constraint.
2. The flat route reads only the record written by v2's
   `n.to_datarecord()`. No pandas before `Model.from_spec` (the existing
   test `test_sources_are_arrow_tables_built_without_pandas` shows how
   this is checked). The datarecord PyPSA tool is out of scope.
3. It adds no rename (a name in the spec is the record's name or a name
   the spec defines) and no per-type copy of a formula (one formula
   covers all component types; a type differs through data, a condition
   or a relation).
4. All earlier flat tests still pass.
5. A network without scenarios is written with one scenario `base`,
   weight 1. Scenario-invariant attributes come from `RE_INVARIANT_ATTRS`.

## Refusals are findings

When mathspec, linopy or datarecord refuses something, or cannot express
it, that is a finding. Write a minimal reproducer (a few lines of YAML and
Python that run on their own). Do NOT work around it in the spec with a
trick, a rename or a per-type copy. You may:

- fix a clear bug in the owning package on its `exp/flat-entity-parity`
  branch (small, with a test, following that repo's `AGENTS.md`), or
- compute route-derived data in DuckDB in `record.py` when the data is a
  plain function of the record (as `committed()` does today), or
- leave the part unported and say exactly what is missing.

Say which of the three you did. Be honest: a feature that is only partly
ported is reported as partly ported, with the failing network and gap.

## Code rules

Typing annotations. No code comments. Lean, DRY, fail fast. Tests:
pytest, parametrized, in `test/test_flat_entity.py`, alongside the
existing ones, reusing their helpers. Tests must stay fast: reuse a
record per network where possible.

## Commits

Commit inside the repo first (conventional commit style, as the repo's
log shows; no "Co-authored-by", no mention of AI), push with
`git -C repos/<name> push -u origin exp/flat-entity-parity` (retry
network errors up to 4 times with backoff; never force-push; if the
push is rejected because the remote moved, fetch and merge, then push).
Then in the workspace: `git add repos/<name> scripts/flat-entity-parity`
(only what you changed), commit, and
`git push -u origin claude/flat-entity-parity-u91q2r` (on rejection:
`git fetch origin claude/flat-entity-parity-u91q2r && git merge --no-edit FETCH_HEAD`,
push again). Do not open issues or PRs.

## What to write down

Create `scripts/flat-entity-parity/results/features/<slug>.md`
(at most 60 lines) with:

- Status: ported / partly ported / not expressible.
- Parity table: network, LP or MILP, objective v2, objective flat,
  relative gap, largest primal gap, largest dual gap.
- Lines: `git diff --numstat <first>^..<last>` of your commits, split
  into flat YAML, flat Python, datarecord, linopy, mathspec, tests.
  And the v2 lines this feature needs: each file or block with its line
  count (YAML and Python apart). Say which v2 helper modules this
  feature makes dead on the flat route.
- Model size on each network: variables and constraints, flat against v2.
- Findings, each with a reproducer, numbered `Fa`, `Fb`, ... (the main
  thread renumbers them).
- What is left out and why.

## Report back to the main thread (at most 30 lines)

Status, the parity table, the line counts, the findings in one line
each, the commits (repo, hash), and whether the pushes worked.
