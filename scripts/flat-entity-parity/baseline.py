import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import xarray as xr

from networks import FEATURE_OF, NETWORKS, OPTIONS

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results" / "baseline"
SUMMARY = HERE / "results" / "baseline.jsonl"
SOLVER: dict[str, Any] = {"threads": 1, "random_seed": 0, "mip_rel_gap": 0.0, "output_flag": False}
LP_ALTERNATIVES: list[dict[str, Any]] = [
    {**SOLVER, "solver": "ipm", "run_crossover": "on", "random_seed": 1},
    {**SOLVER, "simplex_strategy": 4, "random_seed": 7},
]
MILP_ALTERNATIVES: list[dict[str, Any]] = [
    {**SOLVER, "random_seed": 1},
    {**SOLVER, "random_seed": 7},
]
ATOL = 1e-6
RTOL = 1e-6


Values = dict[str, xr.DataArray]


@dataclass
class Baseline:
    summary: dict[str, Any]
    primal: pd.DataFrame
    dual: pd.DataFrame | None

    def primal_of(self, variable: str) -> pd.Series:
        return values_of(self.primal, variable)

    def dual_of(self, constraint: str) -> pd.Series:
        if self.dual is None:
            raise ValueError(f"{self.summary['name']} is a {self.summary['type']}: no duals")
        return values_of(self.dual, constraint)


def values_of(frame: pd.DataFrame, name: str) -> pd.Series:
    rows = frame[frame["variable"] == name]
    if rows.empty:
        raise KeyError(name)
    dims = [c for c in rows.columns if c not in ("variable", "value") and rows[c].notna().any()]
    return rows.set_index(dims)["value"] if dims else rows["value"].reset_index(drop=True)


def long(da: xr.DataArray, name: str) -> pd.DataFrame:
    if not da.dims:
        return pd.DataFrame({"value": [float(da)]}).dropna().assign(variable=name)
    frame = da.to_dataframe("value").reset_index().dropna(subset=["value"])
    frame = frame[[*da.dims, "value"]]
    if "snapshot" in frame and frame["snapshot"].map(type).eq(tuple).all():
        periods = pd.DataFrame(
            frame.pop("snapshot").tolist(), columns=["period", "timestep"], index=frame.index
        )
        frame = pd.concat([periods, frame], axis=1)
    for dim in frame.columns.difference(["value", "snapshot", "period", "timestep"]):
        frame[dim] = frame[dim].astype(str)
    return frame.assign(variable=name)


def write(values: Values, path: Path) -> None:
    frames = [long(da, name) for name, da in values.items()]
    frame = pd.concat(frames, ignore_index=True)
    first = ["variable", *[c for c in frame.columns if c not in ("variable", "value")], "value"]
    for col in first[1:-1]:
        if frame[col].dtype.kind == "f":
            frame[col] = frame[col].astype("Int64")
    frame[first].to_parquet(path, index=False)


def load_baseline(name: str) -> Baseline:
    folder = RESULTS / name
    summary = json.loads((folder / "summary.json").read_text())
    dual_path = folder / "dual.parquet"
    dual = pd.read_parquet(dual_path) if dual_path.exists() else None
    return Baseline(summary, pd.read_parquet(folder / "primal.parquet"), dual)


def differences(a: Values, b: Values) -> dict[str, float]:
    out = {}
    for var in a:
        x, y = a[var].values, b[var].values
        tol = ATOL + RTOL * np.nanmax(np.abs(x), initial=0.0)
        gap = float(np.nanmax(np.abs(x - y), initial=0.0))
        if gap > tol or not np.array_equal(np.isnan(x), np.isnan(y)):
            out[var] = gap
    return out


def primals(m: Any) -> Values:
    return {str(k): v.solution.copy() for k, v in m.variables.items()}


def duals(m: Any) -> Values | None:
    return {str(k): c.dual.copy() for k, c in m.constraints.items()} if m.type == "LP" else None


def resolve(m: Any, options: dict[str, Any]) -> tuple[float, Values, Values | None]:
    status, condition = m.solve(solver_name="highs", **options)
    if status != "ok":
        raise RuntimeError(f"alternative solve {options}: {status} {condition}")
    return m.objective.value, primals(m), duals(m)


def uniqueness(m: Any, objective: float, primal: Values, dual: Values | None) -> dict[str, Any]:
    lp = m.type == "LP"
    primal_diff: dict[str, float] = {}
    dual_diff: dict[str, float] = {}
    objective_gap = 0.0
    for options in LP_ALTERNATIVES if lp else MILP_ALTERNATIVES:
        alt_objective, alt_primal, alt_dual = resolve(m, options)
        objective_gap = max(objective_gap, abs(alt_objective - objective))
        for var, gap in differences(primal, alt_primal).items():
            primal_diff[var] = max(gap, primal_diff.get(var, 0.0))
        if lp:
            for var, gap in differences(dual, alt_dual).items():
                dual_diff[var] = max(gap, dual_diff.get(var, 0.0))
    return {
        "unique": not primal_diff,
        "primal_differs": primal_diff,
        "dual_unique": not dual_diff if lp else None,
        "dual_differs": dual_diff,
        "alternative_objective_gap": objective_gap,
    }


def run(name: str) -> dict[str, Any]:
    n = NETWORKS[name]()
    start = time.perf_counter()
    m = n.optimize.create_model(**OPTIONS.get(name, {}))
    build = time.perf_counter() - start
    start = time.perf_counter()
    status, condition = n.optimize.solve_model(solver_name="highs", solver_options=SOLVER)
    solve = time.perf_counter() - start
    if status != "ok":
        raise RuntimeError(f"{name}: {status} {condition}")
    primal = primals(m)
    dual = duals(m)
    folder = RESULTS / name
    folder.mkdir(parents=True, exist_ok=True)
    write(primal, folder / "primal.parquet")
    if dual is not None:
        write(dual, folder / "dual.parquet")
    summary = {
        "name": name,
        "feature": FEATURE_OF[name],
        "type": m.type,
        "objective": m.objective.value,
        "n_objective": float(n.objective),
        "n_objective_constant": float(n.objective_constant),
        "nvars": int(m.nvars),
        "ncons": int(m.ncons),
        "nnz": int(m.matrices.A.nnz),
        "build_seconds": build,
        "solve_seconds": solve,
        "status": status,
        "condition": condition,
        "options": {k: str(v) for k, v in OPTIONS.get(name, {}).items()},
        "solver_options": SOLVER,
        "variables": sorted(map(str, m.variables)),
        "constraints": sorted(map(str, m.constraints)),
        **uniqueness(m, m.objective.value, primal, dual),
    }
    (folder / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
    return summary


def main(names: list[str]) -> None:
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    NETWORKS["three_bus"]().optimize.create_model()
    keys = [
        "name",
        "feature",
        "type",
        "objective",
        "n_objective",
        "n_objective_constant",
        "nvars",
        "ncons",
        "nnz",
        "build_seconds",
        "solve_seconds",
        "status",
        "unique",
        "dual_unique",
        "primal_differs",
    ]
    lines = []
    for name in names:
        summary = run(name)
        line = {k: summary[k] for k in keys}
        print(json.dumps(line, default=str), flush=True)
        lines.append(json.dumps(line, default=str))
    if names == list(NETWORKS):
        SUMMARY.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:] or list(NETWORKS))
