import logging
import tempfile
import warnings
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
import pypsa
import xarray as xr
from baseline import SOLVER, load_baseline
from networks import NETWORKS
from pypsa.optimization.flat import build_model, open_network

TOLERANCE = 1e-7


def dated(n: pypsa.Network) -> pypsa.Network:
    index = pd.date_range("2020-01-01", periods=len(n.snapshots), freq="h")
    series = {
        (c.name, attribute): frame.set_axis(index)
        for c in n.components
        for attribute, frame in c.dynamic.items()
        if not frame.empty
    }
    n.set_snapshots(index)
    for (component, attribute), frame in series.items():
        n.components[component].dynamic[attribute] = frame
    return n


def without_limit(n: pypsa.Network) -> pypsa.Network:
    n.remove("GlobalConstraint", n.c.global_constraints.static.index)
    return n


def limit_as_bound(n: pypsa.Network) -> pypsa.Network:
    n = without_limit(n)
    cap = pd.Series(1.0, index=n.snapshots)
    cap.iloc[-1] = -0.05
    n.c.stores.dynamic.e_max_pu["co2 atmosphere"] = cap
    return n


VARIANTS: dict[str, tuple[str, Callable[[pypsa.Network], pypsa.Network]]] = {
    "multiport_process, datetime snapshots": ("multiport_process", lambda n: n),
    "multilink, datetime snapshots, no CO2 limit": ("multilink", without_limit),
    "multilink, datetime snapshots, CO2 limit as e_max_pu": (
        "multilink",
        limit_as_bound,
    ),
}


def gap(found: pd.DataFrame, expected: pd.DataFrame) -> float:
    return float(np.abs(found[expected.columns].to_numpy() - expected.to_numpy()).max())


def compare(label: str) -> Any:
    name, reduce = VARIANTS[label]
    n = reduce(dated(NETWORKS[name]()))
    with tempfile.TemporaryDirectory() as folder:
        m = build_model(open_network(n, f"{folder}/r"))
    m.solve("highs", **SOLVER)
    n.optimize(
        solver_name="highs", solver_options=SOLVER, include_objective_constant=False
    )
    sol = m.solution.sel(scenario="base")
    power = sol["power"].transpose("snapshot", "entity").to_pandas()
    c = n.components
    primal = {
        ct: gap(power, c[ct].dynamic.p if ct != "Link" else c[ct].dynamic.p0)
        for ct in ("Generator", "Store", "Link", "Process")
        if not c[ct].empty
    }
    prices = m.constraints["nodal_balance"].dual.sel(scenario="base")
    dual = gap(
        prices.transpose("snapshot", "bus").to_pandas(), c["Bus"].dynamic.marginal_price
    )
    stored = load_baseline(name).summary["objective"]
    print(f"{label}: stored {stored!r} v2 {n.objective!r} flat {m.objective.value!r}")
    print(
        f"  relative gap {abs(m.objective.value - n.objective) / abs(n.objective):.1e}"
    )
    print(f"  primal gaps {primal} dual gap {dual:.1e}")
    print(f"  flat {m.nvars}/{m.ncons}/{m.matrices.A.nnz}", end=" ")
    print(f"v2 {n.model.nvars}/{n.model.ncons}/{n.model.matrices.A.nnz}")
    return m


def fix(v2: Any, variable: str, values: xr.DataArray, dim: str) -> None:
    var = v2.variables[variable]
    held = values.sel({dim: list(var.indexes["name"])}).rename({dim: "name"})
    held = held.drop_vars("scenario", errors="ignore")
    if "snapshot" in held.dims:
        held = held.assign_coords(snapshot=var.indexes["snapshot"])
    mask = held.notnull()
    held = held.fillna(0)
    v2.add_constraints(var >= held - TOLERANCE, name=f"fix-lower-{variable}", mask=mask)
    v2.add_constraints(var <= held + TOLERANCE, name=f"fix-upper-{variable}", mask=mask)


def flat_solution_in_reference(m: Any) -> None:
    n = NETWORKS["multilink"]()
    v2 = n.optimize.create_model()
    sol = m.solution.sel(scenario="base")
    fix(v2, "Link-p", sol["power"], "entity")
    fix(v2, "Store-p", sol["power"], "entity")
    fix(v2, "Store-e", sol["energy"], "storage")
    fix(v2, "Link-p_nom", m.solution["power_capacity"], "entity")
    fix(v2, "Store-e_nom", m.solution["energy_capacity"], "entity")
    status = n.optimize.solve_model(solver_name="highs", solver_options=SOLVER)
    stored = load_baseline("multilink").summary["objective"]
    print(
        f"multilink as listed, v2 fixed to the flat solution within {TOLERANCE}: {status}"
    )
    print(f"  objective {v2.objective.value!r} stored {stored!r}")
    print(f"  relative gap {abs(v2.objective.value - stored) / stored:.1e}")


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    models = {label: compare(label) for label in VARIANTS}
    flat_solution_in_reference(
        models["multilink, datetime snapshots, CO2 limit as e_max_pu"]
    )
