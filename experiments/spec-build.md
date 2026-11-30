# spec-build

Status: running

## Question

Does the spec build of PyPSA PR 2128 work with the heads of linopy `master`
and mathspec `main`, and does the rest of the stack still work against it?

## Branches

| Repository | Branch                          | Commit     | Why it changes                                                        |
| ---------- | ------------------------------- | ---------- | --------------------------------------------------------------------- |
| PyPSA      | `claude/loving-franklin-9ebc0i` | `080b31c1` | PR 2128 (`496a8f6e`), with the `spec` extra pinned to the two heads   |
| datarecord | `claude/loving-franklin-9ebc0i` | `c726447`  | the PyPSA tool no longer imports `_CLASS_MAPPING`, which PR 2128 drops |
| linopy     | `master`                        | `bec6acf`  | unchanged; it already pins mathspec `1ea31a7`                         |
| mathspec   | `main`                          | `1ea31a7`  | unchanged                                                             |

This session can push only `claude/loving-franklin-9ebc0i` to the upstream
repositories, so the branches do not follow `exp/<slug>`.

## Result

The pins in the `spec` extra of PR 2128 were linopy `4e78d4e` and mathspec
`cc53115`. Between those commits and the heads, linopy changes only its
mathspec pin, and mathspec changes only one line in `src/`
(`_sos.py`, #994). `uv lock` in PyPSA resolves the new pins.

| Run (workspace environment)                                                        | Result                              |
| ---------------------------------------------------------------------------------- | ----------------------------------- |
| linopy `test/test_spec_*.py`                                                       | 757 passed, 7 skipped               |
| PyPSA `test_optimization_spec_equivalence.py`, `test_optimization_formulation.py` | 33 passed, 1 xfailed (the known one) |
| PyPSA full suite, `PYPSA_PARAMS__OPTIMIZE__FORMULATION=spec`                       | PENDING                             |
| datarecord full suite, before the fix                                              | 304 errors and failures             |
| datarecord full suite, after the fix                                               | 880 passed, 1 failed, 1 error       |

- PR 2128 removes the private `pypsa.components.legacy._CLASS_MAPPING`
  (commit `5f96423d`). `datarecord/tools/pypsa.py` imports it, so every test
  of the PyPSA tool fails on import. The fix derives the class name from the
  list name, the same rule PR 2128 uses, and works on PyPSA `master` too.
- The one failure left, `test_bus_results_are_keyed_by_bus`, does not come
  from PR 2128: PyPSA `master` already has the output `Bus.net_position`,
  which the test does not expect.
- The one error, `tests/test_store.py`, is a missing `botocore` in the
  workspace environment.

## Landing plan

1. `datarecord`: stop using `_CLASS_MAPPING` (`c726447`). This must land
   before or with PR 2128, and it also works on PyPSA `master`.
2. `pypsa`: PR 2128 bumps the `spec` extra to linopy `bec6acf` and mathspec
   `1ea31a7`. Before merging, it needs a mathspec release and a linopy release
   with `Model.from_spec` (PyPI has mathspec `0.5.0a1` and linopy `0.10.1`;
   `0.10.1` has no `from_spec`).
