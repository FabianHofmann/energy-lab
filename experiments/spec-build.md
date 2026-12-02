# spec-build

Status: answered

Issue: #12

## Question

Does the spec build of PyPSA PR 2128 work with the heads of linopy `master`
and mathspec `main`, and does the rest of the stack still work against it?

## Branches

| Repository | Branch                          | Commit     | Why it changes                                                        |
| ---------- | ------------------------------- | ---------- | --------------------------------------------------------------------- |
| PyPSA      | `claude/loving-franklin-9ebc0i-spec-pins` | `001d80f9` | PR 2128 (`496a8f6e`), the `spec` extra pinned to the two heads, the pandas 3.1 fix |
| datarecord | `claude/loving-franklin-9ebc0i` | `bdd41f3`  | the PyPSA tool no longer imports `_CLASS_MAPPING`, which PR 2128 drops |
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
| PyPSA full suite, `PYPSA_PARAMS__OPTIMIZE__FORMULATION=spec`                       | 3028 passed, 3 failed, 2 errors     |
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
- The three PyPSA failures are in `test_composites.py`, which PR 2128 adds.
  `pypsa/composites.py:432` calls `DataFrame.drop(..., inplace=True)`, which
  pandas 3.1 deprecates, and the suite turns the warning into an error.
  PyPSA's own lock holds pandas 3.0.5, so its CI does not see this; the
  workspace has pandas 3.1.2.
- The two PyPSA errors are a missing `pypower` in the workspace environment.

The answer: yes. The spec build of PR 2128 works with linopy `master` and
mathspec `main`. Two changes are needed around it, neither caused by the
new pins.

## Follow-ups

Tracked in #12.

1. Open: how datarecord's PyPSA tool survives PR 2128, which removes
   `pypsa.components.legacy._CLASS_MAPPING`. Two attempts were closed:
   - energy-models/datarecord#184 derived the class from the list name; a
     reviewer found that too arcane.
   - PyPSA/PyPSA#2231 made `COMPONENT_CLASSES`, `Multiport` and
     `unsuffixed_attrs` public; a reviewer asked to move the tool into PyPSA
     instead. The switch to those names stays on datarecord branch
     `claude/loving-franklin-9ebc0i-public-names` (`8c03906`), and the PyPSA
     side on `claude/loving-franklin-9ebc0i-public-names` (`47312f18`).
   This must be settled before or with PR 2128.
2. `pypsa`: PR 2128 bumps the `spec` extra to linopy `bec6acf` and mathspec
   `1ea31a7`. Before merging, it needs a mathspec release and a linopy release
   with `Model.from_spec` (PyPI has mathspec `0.5.0a1` and linopy `0.10.1`;
   `0.10.1` has no `from_spec`). It should also drop `inplace=True` at
   `pypsa/composites.py:432`, so that it works with pandas 3.1. Both changes
   are on PyPSA branch `claude/loving-franklin-9ebc0i-spec-pins` (`080b31c1`,
   `001d80f9`), on top of the PR head `496a8f6e`; the test of the fix:
   `test_composites.py`, 77 passed with both formulations.
