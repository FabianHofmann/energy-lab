import logging
import tempfile
import warnings
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import pypsa
from baseline import SOLVER, load_baseline
from f03_multiport import dated, fix
from networks import NETWORKS, OPTIONS
from pypsa.optimization.flat import build_model, flat, open_network

RAMPS = [
    "ramp_limit_up",
    "ramp_limit_down",
    "ramp_limit_start_up",
    "ramp_limit_shut_down",
]
COMMITTABLE = ("Generator", "Link", "Process")
EVENTS = ("status", "start_up", "shut_down")


def without_ramp_limits(n: pypsa.Network) -> pypsa.Network:
    n.c.generators.static[RAMPS] = np.nan
    return n


VARIANTS: dict[str, tuple[str, Callable[[pypsa.Network], pypsa.Network]]] = {
    "unit_commitment, datetime snapshots, no ramp limits": (
        "unit_commitment",
        without_ramp_limits,
    ),
    "unit_commitment_link, datetime snapshots": ("unit_commitment_link", lambda n: n),
    "unit_commitment_linearized, datetime snapshots": (
        "unit_commitment_linearized",
        lambda n: n,
    ),
}


def gap(found: pd.DataFrame, expected: pd.DataFrame) -> float:
    return float(np.abs(found[expected.columns].to_numpy() - expected.to_numpy()).max())


def compare(label: str) -> Any:
    name, reduce = VARIANTS[label]
    options = OPTIONS.get(name, {})
    n = reduce(dated(NETWORKS[name]()))
    spec = flat(**options)
    with tempfile.TemporaryDirectory() as folder:
        m = build_model(open_network(n, f"{folder}/r", spec), spec)
    m.solve("highs", **SOLVER)
    n.optimize(
        solver_name="highs",
        solver_options=SOLVER,
        include_objective_constant=False,
        **options,
    )
    sol = m.solution.sel(scenario="base")
    power = sol["power"].transpose("snapshot", "entity").to_pandas()
    c = n.components
    primal = {
        ct: gap(power, c[ct].dynamic.p if ct != "Link" else c[ct].dynamic.p0)
        for ct in ("Generator", "Link")
        if not c[ct].empty
    }
    units = list(sol.indexes["committable"])
    for variable in EVENTS:
        found = sol[variable].transpose("snapshot", "committable").to_pandas()
        solved = [c[ct].dynamic[variable] for ct in COMMITTABLE]
        primal[variable] = gap(found, pd.concat(solved, axis=1)[units])
    stored = load_baseline(name).summary["objective"]
    print(
        f"{label} ({m.type}): stored {stored!r} v2 {n.objective!r} flat {m.objective.value!r}"
    )
    print(
        f"  relative gap {abs(m.objective.value - n.objective) / abs(n.objective):.1e}"
    )
    print(f"  primal gaps {primal}")
    if m.type == "LP":
        prices = m.constraints["nodal_balance"].dual.sel(scenario="base")
        found = prices.transpose("snapshot", "bus").to_pandas()
        print(f"  dual gap {gap(found, c['Bus'].dynamic.marginal_price):.1e}")
    print(f"  flat {m.nvars}/{m.ncons}/{m.matrices.A.nnz}", end=" ")
    print(f"v2 {n.model.nvars}/{n.model.ncons}/{n.model.matrices.A.nnz}")
    return m


def flat_solution_in_reference(name: str, ctype: str, m: Any) -> None:
    n = NETWORKS[name]()
    v2 = n.optimize.create_model(**OPTIONS.get(name, {}))
    sol = m.solution.sel(scenario="base")
    fix(v2, f"{ctype}-p", sol["power"], "entity")
    for variable in EVENTS:
        fix(v2, f"{ctype}-{variable}", sol[variable], "committable")
    status = n.optimize.solve_model(solver_name="highs", solver_options=SOLVER)
    stored = load_baseline(name).summary["objective"]
    print(f"{name} as listed, v2 fixed to the flat solution: {status}")
    print(f"  objective {v2.objective.value!r} stored {stored!r}")
    print(f"  relative gap {abs(v2.objective.value - stored) / stored:.1e}")


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    models = {label: compare(label) for label in VARIANTS}
    flat_solution_in_reference(
        "unit_commitment_link",
        "Link",
        models["unit_commitment_link, datetime snapshots"],
    )
    flat_solution_in_reference(
        "unit_commitment_linearized",
        "Generator",
        models["unit_commitment_linearized, datetime snapshots"],
    )
