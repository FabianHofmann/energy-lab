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
from networks import NETWORKS

sys.path.insert(0, "../../repos/PyPSA/test")
from pypsa.optimization.flat import build_model, open_network
from test_flat_entity import modular_commitment, modular_sized

LIVE = {"modular_sized": modular_sized, "modular_commitment": modular_commitment}
FLOWS = ("Link", "Line")
NOMINAL = {
    "Generator": "p_nom",
    "Link": "p_nom",
    "Line": "s_nom",
    "StorageUnit": "p_nom",
}


def network(name: str) -> pypsa.Network:
    return LIVE[name]() if name in LIVE else dated(NETWORKS[name]())


def dispatch(n: pypsa.Network) -> pd.DataFrame:
    c = n.components
    frames = [
        c[ct].dynamic.p0 if ct in FLOWS else c[ct].dynamic.p
        for ct in ("Generator", "Load", "Store", "StorageUnit", *FLOWS)
        if not c[ct].empty
    ]
    return pd.concat(frames, axis=1)


def capacities(n: pypsa.Network) -> pd.Series:
    c = n.components
    built = [
        c[ct].static[f"{nom}_opt"][c[ct].static[f"{nom}_extendable"]]
        for ct, nom in NOMINAL.items()
        if not c[ct].empty
    ]
    stores = c["Store"].static
    return pd.concat([*built, stores.e_nom_opt[stores.e_nom_extendable]])


def compare(name: str) -> Any:
    n = network(name)
    with tempfile.TemporaryDirectory() as folder:
        m = build_model(open_network(n, f"{folder}/r"))
    m.solve("highs", **SOLVER)
    n.optimize(
        solver_name="highs", solver_options=SOLVER, include_objective_constant=False
    )
    sol = m.solution.sel(scenario="base")
    power = sol["power"].transpose("snapshot", "entity").to_pandas()
    built = pd.concat(
        [sol[v].to_series().dropna() for v in ("power_capacity", "energy_capacity")]
    )
    expected = capacities(n)
    primal = {
        "power": gap(power, dispatch(n)),
        "capacity": float((built[expected.index] - expected).abs().max()),
    }
    if sol.sizes.get("storage"):
        energy = sol["energy"].transpose("snapshot", "storage").to_pandas()
        primal["energy"] = gap(energy, n.c.stores.dynamic.e)
    if sol.sizes.get("committable"):
        for variable in ("status", "start_up", "shut_down"):
            found = sol[variable].transpose("snapshot", "committable").to_pandas()
            expected = n.c.generators.dynamic[variable][found.columns]
            primal[variable] = gap(found, expected)
    stored = load_baseline(name).summary["objective"] if name in NETWORKS else None
    print(f"{name} (flat {m.type}, v2 {n.model.type}): stored {stored!r}")
    print(f"  v2 {n.objective!r} flat {m.objective.value!r}")
    print(
        f"  relative gap {abs(m.objective.value - n.objective) / abs(n.objective):.1e}"
    )
    print(f"  primal gaps {primal}")
    if n.model.type == "LP":
        prices = m.constraints["nodal_balance"].dual.sel(scenario="base")
        found = prices.transpose("snapshot", "bus").to_pandas()
        print(f"  dual gap nodal {gap(found, n.c.buses.dynamic.marginal_price):.1e}")
    print(f"  flat {m.nvars}/{m.ncons}/{m.matrices.A.nnz}", end=" ")
    print(f"v2 {n.model.nvars}/{n.model.ncons}/{n.model.matrices.A.nnz}")
    return m


HELD = {
    "power": ("Generator-p", "Store-p", "Link-p", "Line-s", "StorageUnit-p_dispatch"),
    "store_power": ("StorageUnit-p_store",),
    "energy": ("Store-e", "StorageUnit-state_of_charge"),
    "power_capacity": (
        "Generator-p_nom",
        "Link-p_nom",
        "Line-s_nom",
        "StorageUnit-p_nom",
    ),
    "energy_capacity": ("Store-e_nom",),
    "module_count": tuple(
        f"{ct}-n_mod" for ct in ("Generator", "Link", "Line", "Store", "StorageUnit")
    ),
}


def flat_solution_in_reference(name: str, m: Any) -> None:
    n = NETWORKS[name]() if name in NETWORKS else LIVE[name]()
    v2 = n.optimize.create_model()
    sol = m.solution.sel(scenario="base")
    for variable, names in HELD.items():
        values = (
            sol[variable].rename(storage="entity")
            if "storage" in sol[variable].dims
            else sol[variable]
        )
        for held in names:
            if held in v2.variables:
                fix(v2, held, values, "entity")
    status = n.optimize.solve_model(solver_name="highs", solver_options=SOLVER)
    reference = (
        load_baseline(name).summary["objective"]
        if name in NETWORKS
        else m.objective.value
    )
    gap_ = abs(v2.objective.value - reference) / reference
    print(f"{name} as listed, v2 fixed to the flat solution: {status}")
    print(f"  objective {v2.objective.value!r} against {reference!r}: {gap_:.1e}")


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    np.set_printoptions(precision=3)
    models = {
        name: compare(name)
        for name in (
            "modular",
            "capacity_limits",
            "modular_sized",
            "modular_commitment",
        )
    }
    for name in ("capacity_limits", "modular_sized"):
        flat_solution_in_reference(name, models[name])
