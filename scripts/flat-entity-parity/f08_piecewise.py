import logging
import sys
import tempfile
import warnings
from typing import Any

import numpy as np
import pandas as pd
import pypsa
from pypsa.optimization.flat import build_model, flat, open_network

from baseline import SOLVER, load_baseline
from f03_multiport import dated, fix
from networks import FEATURES, NETWORKS, OPTIONS

sys.path.insert(0, "../../repos/PyPSA/test")
from test_flat_entity import (
    curved_costs,
    curved_ports,
    curved_primary,
    curved_storage,
)


def off_the_kink() -> pypsa.Network:
    n = dated(NETWORKS["piecewise_convex_marginal"]())
    n.c.loads.static.p_set = 60.0
    return n


CURVED = (curved_costs, curved_ports, curved_primary, curved_storage)
LIVE = {f.__name__: f for f in (off_the_kink, *CURVED)}


def ordered(values: Any) -> np.ndarray:
    held = np.abs(np.asarray(values, dtype=float).ravel())
    return np.sort(held[~np.isnan(held)])


def primal_gap(n: pypsa.Network, m: Any) -> float:
    sol = m.solution.sel(scenario="base")
    power = sol["power"].transpose("snapshot", "entity").to_pandas()
    c = n.components
    frames = [c[ct].dynamic.p for ct in ("Generator", "Load", "Process", "Store")]
    flows = [c["Link"].dynamic.p0, c["StorageUnit"].dynamic.p_dispatch]
    expected = pd.concat([*frames, *flows], axis=1)
    gaps = [
        float(np.abs(power[expected.columns].to_numpy() - expected.to_numpy()).max())
    ]
    built = m.solution["power_capacity"].to_series().dropna()
    if len(built):
        gaps.append(
            float((built - c["Generator"].static.p_nom_opt[built.index]).abs().max())
        )
    cost = (
        sol["curve_running_cost"]
        * sol["curve_running_cost"]
        .entity.to_series()
        .map(c["Generator"].static.p_nom)
        .to_xarray()
    )
    if cost.notnull().any():
        v2 = n.model.variables["Generator-marginal_cost_piecewise"].solution
        gaps.append(float(np.abs(ordered(cost) - ordered(v2)).max()))
    return max(gaps)


def dual_gap(n: pypsa.Network, m: Any) -> float:
    found = m.constraints["nodal_balance"].dual.sel(scenario="base")
    expected = n.model.constraints["Bus-nodal_balance"].dual
    return float(np.abs(ordered(found) - ordered(expected)).max())


def compare(name: str) -> None:
    options = OPTIONS.get(name, {})
    n = LIVE[name]() if name in LIVE else dated(NETWORKS[name]())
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
    gap = abs(m.objective.value - n.objective) / abs(n.objective)
    print(f"{name}: flat {m.type}, v2 {n.model.type}, options {options}")
    print(f"  v2 {n.objective!r} flat {m.objective.value!r} relative gap {gap:.1e}")
    print(f"  primal gap {primal_gap(n, m):.1e}", end=" ")
    print(f"dual gap {dual_gap(n, m):.1e}" if m.type == "LP" else "no duals")
    print(f"  flat {m.nvars}/{m.ncons}/{m.matrices.A.nnz}", end=" ")
    print(f"v2 {n.model.nvars}/{n.model.ncons}/{n.model.matrices.A.nnz}")
    if name in NETWORKS:
        held(name, m)


def held(name: str, m: Any) -> None:
    base = load_baseline(name).summary
    n = NETWORKS[name]()
    v2 = n.optimize.create_model(**OPTIONS.get(name, {}))
    fix(v2, "Generator-p", m.solution["power"].sel(scenario="base"), "entity")
    if "Generator-p_nom" in v2.variables:
        fix(v2, "Generator-p_nom", m.solution["power_capacity"], "entity")
    status = n.optimize.solve_model(solver_name="highs", solver_options=SOLVER)
    gap = abs(v2.objective.value - base["objective"]) / abs(base["objective"])
    print(f"  stored {base['objective']!r}, unique {base['unique']}", end="; ")
    print(f"v2 as listed, fixed to the flat solution: {status}, gap {gap:.1e}")


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    for name in sys.argv[1:] or [*FEATURES["f08_piecewise"], *LIVE]:
        compare(name)
