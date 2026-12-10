import logging
import sys
import tempfile
import warnings
from typing import Any

import numpy as np
import pandas as pd
import pypsa
import xarray as xr
from pypsa.optimization.flat import build_model, open_network

from baseline import SOLVER, load_baseline
from f03_multiport import dated, fix
from networks import FEATURES, NETWORKS

sys.path.insert(0, "../../repos/PyPSA/test")
from test_flat_entity import maintenance_mixed

LIVE = {"maintenance_mixed": maintenance_mixed}
TYPES = ("Generator", "Link", "Process")


def v2_values(n: pypsa.Network, attribute: str) -> pd.DataFrame:
    c = n.components
    frames = [c[ct].dynamic[attribute] for ct in TYPES if attribute in c[ct].dynamic]
    return pd.concat([f for f in frames if not f.empty], axis=1)


def gap(found: xr.DataArray, expected: pd.DataFrame, dim: str) -> float:
    if expected.empty:
        return 0.0
    table = found.sel(scenario="base").transpose("snapshot", dim).to_pandas()
    expected = expected[[c for c in expected.columns if c in table.columns]]
    return float(np.abs(table[expected.columns].to_numpy() - expected.to_numpy()).max())


def primal_gaps(n: pypsa.Network, m: Any) -> dict[str, float]:
    sol = m.solution
    flows = pd.concat(
        [n.c.generators.dynamic.p, n.c.processes.dynamic.p, n.c.links.dynamic.p0], axis=1
    )
    gaps = {
        "power": gap(sol["power"], flows, "entity"),
        "maintenance": gap(sol["maintenance"], v2_values(n, "maintenance"), "maintainable"),
        "maintenance_start": gap(
            sol["maintenance_start"], v2_values(n, "maintenance_start"), "maintainable"
        ),
    }
    built = sol["power_capacity"].to_series().dropna()
    if len(built):
        p_nom_opt = pd.concat([n.c[ct].static.p_nom_opt for ct in TYPES])
        gaps["capacity"] = float((built - p_nom_opt[built.index]).abs().max())
    if "status" in sol and sol.sizes["committable"]:
        gaps["status"] = gap(sol["status"], v2_values(n, "status"), "committable")
    return gaps


def solve_flat(n: pypsa.Network) -> Any:
    with tempfile.TemporaryDirectory() as folder:
        m = build_model(open_network(n, f"{folder}/r"))
    m.solve("highs", **SOLVER)
    return m


def compare(name: str) -> None:
    n = LIVE[name]() if name in LIVE else dated(NETWORKS[name]())
    m = solve_flat(n)
    n.optimize(solver_name="highs", solver_options=SOLVER, include_objective_constant=False)
    rel = abs(m.objective.value - n.objective) / abs(n.objective)
    print(f"{name}: flat {m.type}, v2 {n.model.type}")
    print(f"  v2 {n.objective!r} flat {m.objective.value!r} relative gap {rel:.1e}")
    print("  primal gaps", {k: f"{v:.1e}" for k, v in primal_gaps(n, m).items()})
    print(f"  flat {m.nvars}/{m.ncons}/{m.matrices.A.nnz}", end=" ")
    print(f"v2 {n.model.nvars}/{n.model.ncons}/{n.model.matrices.A.nnz}")
    held(name, n, m)


def widened(v2: Any, variable: str, values: xr.DataArray) -> xr.DataArray:
    dim = next(d for d in values.dims if d not in ("snapshot", "scenario"))
    return values.reindex({dim: list(v2.variables[variable].indexes["name"])})


def held(name: str, solved: pypsa.Network, m: Any) -> None:
    n = NETWORKS[name]() if name in NETWORKS else LIVE[name]()
    v2 = n.optimize.create_model()
    sol = m.solution.sel(scenario="base")
    for ct in TYPES:
        if f"{ct}-p" in v2.variables:
            fix(v2, f"{ct}-p", sol["power"], "entity")
        if f"{ct}-p_nom" in v2.variables:
            fix(v2, f"{ct}-p_nom", m.solution["power_capacity"], "entity")
        for variable in ("maintenance", "maintenance_start", "maintenance_capacity"):
            if f"{ct}-{variable}" in v2.variables:
                fix(v2, f"{ct}-{variable}", widened(v2, f"{ct}-{variable}", sol[variable]), "maintainable")
        for variable in ("status", "start_up", "shut_down"):
            if f"{ct}-{variable}" in v2.variables:
                fix(v2, f"{ct}-{variable}", widened(v2, f"{ct}-{variable}", sol[variable]), "committable")
    status = n.optimize.solve_model(solver_name="highs", solver_options=SOLVER)
    target = load_baseline(name).summary["objective"] if name in NETWORKS else solved.objective
    rel = abs(v2.objective.value - target) / abs(target)
    print(f"  v2 as listed, fixed to the flat solution: {status}, gap to {target!r}: {rel:.1e}")


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    for name in sys.argv[1:] or [*FEATURES["f09_maintenance"], *LIVE]:
        compare(name)
