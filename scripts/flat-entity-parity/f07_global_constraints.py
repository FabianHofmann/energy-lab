import logging
import sys
import tempfile
import warnings
from typing import Any

import numpy as np
import pandas as pd
import pypsa

from baseline import SOLVER, load_baseline
from f03_multiport import dated, fix
from f04_commitment import gap
from f06_capacity import HELD, capacities, dispatch
from networks import NETWORKS, OPTIONS

from pypsa.optimization.flat import build_model, open_network

ROWS = ("global_constraint_upper", "global_constraint_lower", "global_constraint_fix")
REFERENCE = (
    "ac_dc_meshed_operational_limit",
    "storage_hvdc_operational_limit",
    "ac_dc_meshed_transmission_limits",
    "ac_dc_meshed",
    "storage_hvdc",
)
DATED = ("multilink",)


def mu(m: Any) -> pd.Series:
    duals = [
        m.constraints[r].dual.sel(scenario="base").to_series().dropna()
        for r in ROWS
        if r in m.constraints
    ]
    return pd.concat(duals)


def compare(name: str, relabel: bool = False) -> None:
    n = NETWORKS[name]()
    if relabel:
        n = dated(n)
    with tempfile.TemporaryDirectory() as folder:
        m = build_model(open_network(n, f"{folder}/r"))
    m.solve("highs", **SOLVER)
    n.optimize(
        solver_name="highs",
        solver_options=SOLVER,
        include_objective_constant=False,
        **OPTIONS.get(name, {}),
    )
    base = load_baseline(name)
    stored = base.summary["objective"] + base.summary["n_objective_constant"]
    sol = m.solution.sel(scenario="base")
    power = sol["power"].transpose("snapshot", "entity").to_pandas()
    built = pd.concat(
        [sol[v].to_series().dropna() for v in ("power_capacity", "energy_capacity")]
    )
    expected = capacities(n)
    frames = dispatch(n).set_axis(power.index)
    units = n.c.storage_units.dynamic.p_dispatch
    frames[units.columns] = units.to_numpy()
    per_type = {
        ct: gap(power, frames[list(n.components[ct].static.index)])
        for ct in ("Generator", "Store", "StorageUnit", "Link", "Line")
        if not n.components[ct].empty
    }
    limit = mu(m)
    v2_mu = n.c.global_constraints.static.mu[limit.index]
    print(
        f"{name}{' (datetime snapshots)' if relabel else ''}: flat {m.type}, v2 {n.model.type}"
    )
    print(
        f"  stored + constant {stored!r} v2 {n.objective!r} flat {m.objective.value!r}"
    )
    print(
        f"  relative gap to stored {abs(m.objective.value - stored) / abs(stored):.1e}"
    )
    print(f"  capacity gap {float((built[expected.index] - expected).abs().max()):.1e}")
    print(f"  power gap by type {per_type}")
    print(f"  not unique in the baseline {sorted(base.summary['primal_differs'])}")
    print(f"  mu flat {limit.to_dict()} v2 {v2_mu.to_dict()}")
    prices = m.constraints["nodal_balance"].dual.sel(scenario="base")
    found = prices.transpose("snapshot", "bus").to_pandas()
    v2_prices = n.model.constraints["Bus-nodal_balance"].dual.squeeze(drop=True)
    expected_prices = v2_prices.transpose("snapshot", ...).to_pandas()
    print(
        f"  dual gap nodal {gap(found.set_axis(expected_prices.index), expected_prices):.1e}"
    )
    print(f"  flat {m.nvars}/{m.ncons}/{m.matrices.A.nnz}", end=" ")
    print(f"v2 {n.model.nvars}/{n.model.ncons}/{n.model.matrices.A.nnz}")
    held(name, m, stored - base.summary["n_objective_constant"])


def held(name: str, m: Any, reference: float) -> None:
    n = NETWORKS[name]()
    v2 = n.optimize.create_model(**OPTIONS.get(name, {}))
    sol = m.solution.sel(scenario="base")
    for variable, names in HELD.items():
        values = sol[variable]
        if "storage" in values.dims:
            values = values.rename(storage="entity")
        if "snapshot" in values.dims:
            values = values.assign_coords(snapshot=n.snapshots)
        for v2_name in names:
            if v2_name in v2.variables:
                fix(v2, v2_name, values, "entity")
    status = n.optimize.solve_model(solver_name="highs", solver_options=SOLVER)
    gap_ = abs(v2.objective.value - reference) / abs(reference)
    print(
        f"  v2 as listed, fixed to the flat solution: {status}, {v2.objective.value!r}, gap {gap_:.1e}"
    )


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    np.set_printoptions(precision=3)
    wanted = sys.argv[1:] or [*REFERENCE, *DATED]
    for name in wanted:
        compare(name, relabel=name in DATED)
