import logging
import sys
import tempfile
import warnings
from typing import Any

import mathspec
import numpy as np
import pandas as pd
import pypsa
from pypsa.optimization.flat import build_model, open_network

from baseline import SOLVER, load_baseline
from networks import NETWORKS

sys.path.insert(0, "../../repos/PyPSA/test")
from test_flat_entity import (
    RISK,
    stochastic_committed,
    stochastic_limited,
    stochastic_maintained,
)

REFERENCE = "ac_dc_meshed_stochastic"
LIVE = {
    "stochastic_limited": stochastic_limited,
    "stochastic_committed": stochastic_committed,
    "stochastic_maintained": stochastic_maintained,
}
NOMINAL = {"Generator": "p_nom", "Link": "p_nom", "Line": "s_nom", "StorageUnit": "p_nom"}
POWER = {"Generator-p": "entity", "Line-s": "entity", "Link-p": "entity"}
LIMITS = ("global_constraint_upper", "global_constraint_lower", "global_constraint_fix")
ORDERED_TUPLE = {
    "dimensions": {
        "period": {"dtype": "int", "ordered": True},
        "timestep": {"dtype": "datetime", "ordered": True},
        "snapshot": {"over": ["period", "timestep"], "ordered": True},
    }
}


def solve_flat(n: pypsa.Network) -> Any:
    with tempfile.TemporaryDirectory() as folder:
        m = build_model(open_network(n, f"{folder}/r"), risk_preference=n.risk_preference)
    m.solve("highs", **SOLVER)
    return m


def stored(frame: pd.Series, dim: str) -> pd.Series:
    rows = frame.reset_index().rename(columns={"name": dim})
    rows["snapshot"] = pd.to_datetime(rows["snapshot"])
    return rows.set_index(["scenario", "snapshot", dim])["value"]


def gap(found: pd.Series, expected: pd.Series) -> float:
    aligned = found.reorder_levels(expected.index.names).reindex(expected.index)
    return float(np.abs(aligned.to_numpy() - expected.to_numpy()).max())


def reference() -> None:
    m = solve_flat(NETWORKS[REFERENCE]())
    b = load_baseline(REFERENCE)
    v2 = b.summary["objective"] + b.summary["n_objective_constant"]
    power = m.solution["power"].to_series()
    capacity = m.solution["power_capacity"].to_series()
    primal = [gap(power, stored(b.primal_of(v), "entity")) for v in POWER]
    for ct, nom in NOMINAL.items():
        if f"{ct}-{nom}" in set(b.primal["variable"]):
            chosen = b.primal_of(f"{ct}-{nom}")
            names = chosen.index.get_level_values("name")
            primal.append(float(np.abs(capacity[names].to_numpy() - chosen.to_numpy()).max()))
    prices = m.constraints["nodal_balance"].dual.to_series()
    nodal = gap(prices, stored(b.dual_of("Bus-nodal_balance"), "bus"))
    mu = m.constraints["global_constraint_upper"].dual.sel(global_constraint="co2_limit")
    limit = b.dual_of("GlobalConstraint-co2_limit")
    limit_gap = float(np.abs(mu.to_series()[limit.index].to_numpy() - limit.to_numpy()).max())
    print(f"{REFERENCE} as listed: flat {m.type}, v2 {b.summary['type']}")
    print(f"  v2 {v2!r} flat {m.objective.value!r} relative gap {abs(m.objective.value - v2) / v2:.1e}")
    print(f"  primal gap {max(primal):.1e} nodal dual gap {nodal:.1e} mu gap {limit_gap:.1e}")
    print(f"  flat {m.nvars}/{m.ncons}/{m.matrices.A.nnz}", end=" ")
    print(f"v2 {b.summary['nvars']}/{b.summary['ncons']}/{b.summary['nnz']}")


def live(label: str, n: pypsa.Network) -> None:
    m = solve_flat(n)
    n.optimize(solver_name="highs", solver_options=SOLVER, include_objective_constant=False)
    v2 = n.model
    capacity = m.solution["power_capacity"].to_series()
    gaps = {}
    for ct, nom in NOMINAL.items():
        if f"{ct}-{nom}" in v2.variables:
            chosen = v2.solution[f"{ct}-{nom}"].to_series().dropna()
            gaps[ct] = float(np.abs(capacity[chosen.index].to_numpy() - chosen.to_numpy()).max())
    if "CVaR" in v2.variables:
        gaps["cvar"] = abs(float(m.solution["cvar"]) - float(v2.solution["CVaR"]))
        gaps["value_at_risk"] = abs(float(m.solution["value_at_risk"]) - float(v2.solution["CVaR-theta"]))
    if m.type == "LP" and len(n.c.global_constraints.static):
        held = [m.constraints[r].dual.to_series() for r in LIMITS if r in m.constraints]
        mu = pd.concat(held).dropna()
        names = n.c.global_constraints.static.index.unique("name")
        duals = {name: v2.constraints[f"GlobalConstraint-{name}"].dual.to_series() for name in names}
        expected = pd.concat(duals, names=["global_constraint"])
        gaps["mu"] = gap(mu, expected)
    rel = abs(m.objective.value - n.objective) / abs(n.objective)
    print(f"{label}: flat {m.type}, v2 {v2.type}")
    print(f"  v2 {n.objective!r} flat {m.objective.value!r} relative gap {rel:.1e}")
    print("  gaps", {k: f"{v:.1e}" for k, v in gaps.items()})
    print(f"  flat {m.nvars}/{m.ncons}/{m.matrices.A.nnz}", end=" ")
    print(f"v2 {v2.nvars}/{v2.ncons}/{v2.matrices.A.nnz}")


def dated_periods(n: pypsa.Network) -> pypsa.Network:
    steps = n.snapshots.get_level_values("timestep")
    hours = pd.Timestamp("2020-01-01") + pd.to_timedelta(steps, unit="h")
    periods = n.snapshots.get_level_values("period")
    index = pd.MultiIndex.from_arrays([periods, hours], names=["period", "timestep"])
    series = {
        (c.name, attribute): frame.set_axis(index)
        for c in n.components
        for attribute, frame in c.dynamic.items()
        if not frame.empty
    }
    weightings = n.investment_period_weightings.copy()
    n.set_snapshots(index)
    n.investment_period_weightings = weightings
    for (component, attribute), frame in series.items():
        n.components[component].dynamic[attribute] = frame
    return n


def refused(label: str, action: Any) -> None:
    try:
        action()
    except Exception as error:  # noqa: BLE001
        print(f"{label}: {type(error).__name__}: {str(error)[:330]}")
    else:
        print(f"{label}: not refused")


def periods() -> None:
    for name in ("multi_period", "multi_period_storage_stochastic"):
        refused(f"{name} as listed, to_datarecord", NETWORKS[name]().to_datarecord)
        n = dated_periods(NETWORKS[name]())
        record = n.to_datarecord()
        print(f"{name}, datetime timesteps: snapshot over {record.schema.over('snapshot')}")
        refused(f"{name}, datetime timesteps, flat build", lambda n=n: solve_flat(n))
    refused("mathspec, an ordered dimension with members", lambda: mathspec.to_spec(ORDERED_TUPLE))


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    reference()
    risky = NETWORKS[REFERENCE]()
    risky.set_risk_preference(alpha=0.9, omega=0.5)
    live(f"{REFERENCE}, risk preference alpha 0.9 omega 0.5", risky)
    for label, network in LIVE.items():
        live(label, network())
    averse = stochastic_limited()
    averse.set_risk_preference(**RISK)
    live(f"stochastic_limited, risk preference {RISK}", averse)
    periods()
