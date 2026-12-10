import logging
import tempfile
import warnings
from typing import Any

import numpy as np
import pandas as pd
import pypsa
from baseline import SOLVER, load_baseline
from f03_multiport import dated, fix
from f04_commitment import COMMITTABLE, EVENTS, gap
from networks import NETWORKS, OPTIONS
from pypsa.optimization.flat import build_model, flat, open_network

NAMES = ["ramping", "ramping_extendable_link", "process_ramp", "unit_commitment"]
TYPES = ("Generator", "Link", "Process")


def dispatch(n: pypsa.Network, ct: str) -> pd.DataFrame:
    return n.components[ct].dynamic.p0 if ct == "Link" else n.components[ct].dynamic.p


def compare(name: str) -> Any:
    options = OPTIONS.get(name, {})
    n = dated(NETWORKS[name]())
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
    primal = {ct: gap(power, dispatch(n, ct)) for ct in TYPES if not c[ct].empty}
    built = sol["power_capacity"].to_series().dropna()
    if not built.empty:
        p_nom_opt = c["Generator"].static.p_nom_opt
        primal["p_nom"] = float((built - p_nom_opt.reindex(built.index)).abs().max())
    if sol.sizes.get("committable"):
        units = list(sol.indexes["committable"])
        for variable in EVENTS:
            found = sol[variable].transpose("snapshot", "committable").to_pandas()
            solved = [c[ct].dynamic[variable] for ct in COMMITTABLE]
            primal[variable] = gap(found, pd.concat(solved, axis=1)[units])
    stored = load_baseline(name).summary["objective"]
    print(
        f"{name} ({m.type}): stored {stored!r} v2 {n.objective!r} flat {m.objective.value!r}"
    )
    print(
        f"  relative gap {abs(m.objective.value - n.objective) / abs(n.objective):.1e}"
    )
    print(f"  primal gaps {primal}")
    if n.model.type == "LP":
        prices = m.constraints["nodal_balance"].dual.sel(scenario="base")
        found = prices.transpose("snapshot", "bus").to_pandas()
        print(f"  dual gap nodal {gap(found, c['Bus'].dynamic.marginal_price):.1e}")
        for direction in ("up", "down"):
            flat_mu = m.constraints[f"ramp_{direction}_limit"].dual
            gaps = [0.0]
            for ct in TYPES:
                key = f"{ct}-p-ramp_limit_{direction}"
                if key in n.model.constraints:
                    v2_mu = n.model.constraints[key].dual.rename(name="entity")
                    found = flat_mu.sel(entity=v2_mu.indexes["entity"])
                    gaps.append(float(np.nanmax(np.abs(found - v2_mu))))
            print(f"  dual gap ramp_{direction}_limit {max(gaps):.1e}")
    rows = {k: m.constraints[k].ncons for k in m.constraints if k.startswith("ramp_")}
    v2_rows = {k: c.ncons for k, c in n.model.constraints.items() if "ramp_limit" in k}
    print(f"  ramp rows flat {rows} v2 {v2_rows}")
    print(f"  flat {m.nvars}/{m.ncons}/{m.matrices.A.nnz}", end=" ")
    print(f"v2 {n.model.nvars}/{n.model.ncons}/{n.model.matrices.A.nnz}")
    return m


def flat_solution_in_reference(name: str, m: Any) -> None:
    n = NETWORKS[name]()
    v2 = n.optimize.create_model(**OPTIONS.get(name, {}))
    sol = m.solution.sel(scenario="base")
    for ct in TYPES:
        if f"{ct}-p" in v2.variables:
            fix(v2, f"{ct}-p", sol["power"], "entity")
    status = n.optimize.solve_model(solver_name="highs", solver_options=SOLVER)
    stored = load_baseline(name).summary["objective"]
    print(f"{name} as listed, v2 fixed to the flat solution: {status}")
    print(f"  objective {v2.objective.value!r} stored {stored!r}")
    print(f"  relative gap {abs(v2.objective.value - stored) / stored:.1e}")


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    models = {name: compare(name) for name in NAMES}
    flat_solution_in_reference(
        "ramping_extendable_link", models["ramping_extendable_link"]
    )
