# Full PyPSA suites: merge vs both heads

Ran: `PYTHONPATH=<checkout> uv run --project <workspace> --with pytest-xdist pytest test -n 4 -q -rfE`,
in the workspace env (`--with pytest-xdist` is an ephemeral overlay; xdist is not in the env).

| checkout | commit | passed | failed | errors | skipped | time |
| --- | --- | --- | --- | --- | --- | --- |
| merge `exp/spec-on-record` | `b4c9e9a4` | 3689 | 4 | 2 | 569 | 1102 s |
| spec head `feat/mathspec-formulation` | `9e7a7648` | 3206 | 4 | 2 | 493 | 566 s |
| backend head `datarecord-backend` | `ab8b65d7` | 3238 | 1 | 2 | 518 | 923 s |

The merge fails exactly the union of the heads' failures. It adds none.

| test | merge | spec | backend | cause |
| --- | --- | --- | --- | --- |
| `test_composites.py::test_a_refused_add_leaves_the_network_unchanged[names5-…-length 3]` | F | F | – | `Pandas4Warning`: `DataFrame.drop(inplace=)` deprecated in pandas 3.1 |
| `test_composites.py::test_a_refused_add_leaves_the_network_unchanged[names6-…-align]` | F | F | – | same |
| `test_composites.py::test_a_refused_first_add_adds_no_columns` | F | F | – | same |
| `test_optimization_scaling.py::test_scaling_policy[multi_period-create-kwargs6]` | F | F | F | `Carrier-growth_limit` gets scaling 0.001 |
| `test_lpf_against_pypower.py`, `test_pf_against_pypower.py` | E | E | E | `pypower` not installed in the workspace env |
