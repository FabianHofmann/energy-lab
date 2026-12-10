import logging
import sys
import tempfile
import warnings
from typing import Any

import mathspec
import pandas as pd
import pypsa
import yaml
from mathspec.errors import LanguageError
from pypsa.optimization.flat import build_model, flat, open_network, set_results

from baseline import SOLVER, load_baseline
from f03_multiport import dated, fix
from networks import FEATURES, NETWORKS, OPTIONS

CCL = """
dimensions:
  ccl: {dtype: str}
relations:
  entity_ccl: {key: entity, values: ccl, missing: absent}
given:
  parameters:
    min: {dims: [scenario, ccl]}
    max: {dims: [scenario, ccl]}
constraints:
  ccl_min:
    dims: [scenario, ccl]
    expression: sum(power_capacity, over=entity, by=entity_ccl[ccl]) >= min
  ccl_max:
    dims: [scenario, ccl]
    expression: sum(power_capacity, over=entity, by=entity_ccl[ccl]) <= max
"""
HALF = """
expressions:
  power_max_pu:
    cases:
      half:
        when: generator AND power_extendable AND NOT has_status
        expression: 0.5 * p_max_pu
"""
FULL_LOAD_HOURS = """
given:
  parameters:
    full_load_hours_min: {dims: [scenario, entity]}
constraints:
  full_load_hours:
    dims: [scenario, entity]
    where: full_load_hours_min > 0 AND power_extendable AND generator
    expression: >-
      sum(power * snapshot_weighting_generators, over=snapshot)
      >= full_load_hours_min * power_capacity
"""
PATCHES = {
    "groups_ccl": CCL,
    "ac_dc_meshed_half_override": HALF,
    "ac_dc_meshed_full_load_hours": FULL_LOAD_HOURS,
}
ROWS = {
    "groups_ccl": {"ccl_min": "ccl_min", "ccl_max": "ccl_max"},
    "ac_dc_meshed_half_override": {},
    "ac_dc_meshed_full_load_hours": {"full_load_hours": "Generator_full_load_hours"},
}
FLOWS = {"Generator": "p", "Link": "p0", "Line": "p0"}
NOMINAL = {"Generator": "p_nom", "Link": "p_nom", "Line": "s_nom"}
POWER = {"Generator": "Generator-p", "Link": "Link-p", "Line": "Line-s"}

MEMBERSHIP = """
dimensions:
  entity: {dtype: str}
  bus: {dtype: str}
  carrier: {dtype: str}
  country: {dtype: str}
  ccl: {dtype: str}
relations:
  entity_carrier: {key: entity, values: carrier, missing: absent}
  entity_bus: {key: entity, values: bus, missing: absent}
  bus_country: {key: bus, values: country, missing: absent}
  ccl_country: {key: ccl, values: country, missing: absent}
  ccl_carrier: {key: ccl, values: carrier, missing: absent}
parameters:
  cap: {dims: [ccl], missing: absent}
variables:
  x: {dims: [entity], bounds: {lower: 0}}
objective: {sense: minimize, expression: "sum(x, over=entity)"}
"""
BY_CARRIER_AND_BUS = "sum(x, over=entity, by=[entity_carrier[carrier], entity_bus[bus]])"
BY_BUS = "sum(sum(x, over=entity, by=entity_bus[bus]), over=bus, by=bus_country[country])"
ATTEMPTS = {
    "one key, a chain of relations": f"at({BY_BUS}, by=ccl_country[country]) <= cap",
    "two keys, grouped at once": (
        f"at(at({BY_CARRIER_AND_BUS}, by=ccl_carrier[carrier]), by=ccl_country[country]) <= cap"
    ),
    "two keys, a spread onto the bus": (
        "at(sum(sum(x, by=entity_bus[bus]), over=entity, by=entity_carrier[carrier]),"
        " by=ccl_carrier[carrier]) <= cap"
    ),
    "two keys, a condition": "sum(x, over=entity) <= cap",
}


def refusals() -> None:
    for label, text in ATTEMPTS.items():
        spec = yaml.safe_load(MEMBERSHIP)
        spec["constraints"] = {"limit": {"dims": ["ccl"], "expression": text}}
        if label.endswith("condition"):
            same = "entity_carrier[carrier] == ccl_carrier[carrier]"
            spec["conditions"] = {"member": {"condition": same}}
        try:
            mathspec.to_spec(spec)
            print(f"{label}: loads")
        except LanguageError as error:
            print(f"{label}: {str(error).splitlines()[0]}")


def lines(patch: Any) -> int:
    text = (
        patch
        if isinstance(patch, str)
        else yaml.safe_dump(patch, width=200, default_flow_style=None)
    )
    return sum(1 for line in text.splitlines() if line.strip())


def solve_flat(n: pypsa.Network, patch: str, rows: list[str]) -> Any:
    spec = flat(overrides=[patch])
    with tempfile.TemporaryDirectory() as folder:
        record = open_network(n, f"{folder}/r", spec)
        m = build_model(record, spec)
        m.solve("highs", **SOLVER)
        set_results(record, m)
        kept = {row: len(record.attributes[row].fetchall()) for row in rows}
    print(f"  duals read back from the record, rows per constraint: {kept}")
    return m


def primal_gaps(n: pypsa.Network, m: Any) -> dict[str, float]:
    c = n.components
    flows = pd.concat([c[ct].dynamic[attr] for ct, attr in FLOWS.items()], axis=1)
    power = m.solution["power"].sel(scenario="base").transpose("snapshot", "entity")
    found = power.to_pandas()[flows.columns]
    built = m.solution["power_capacity"].to_series().dropna()
    chosen = pd.concat([c[ct].static[f"{nom}_opt"] for ct, nom in NOMINAL.items()])
    return {
        "power": float((found.to_numpy() - flows.to_numpy()).__abs__().max()),
        "capacity": float((built - chosen[built.index]).abs().max()),
    }


def dual_gaps(name: str, n: pypsa.Network, m: Any) -> dict[str, float]:
    gaps = {}
    for row, reference in ROWS[name].items():
        found = m.constraints[row].dual.to_series().dropna().droplevel("scenario")
        expected = n.model.constraints[reference].dual.to_series().dropna()
        expected = expected.droplevel("scenario").rename_axis(found.index.name)
        assert set(found.index) == set(expected.index)
        gaps[row] = float((found - expected).abs().max())
    price = m.constraints["nodal_balance"].dual.sel(scenario="base")
    expected = n.model.constraints["Bus-nodal_balance"].dual.sel(scenario="base")
    table = price.transpose("snapshot", "bus").to_pandas()
    reference = expected.transpose("snapshot", "name").to_pandas()[table.columns]
    gaps["nodal_balance"] = float(abs(table.to_numpy() - reference.to_numpy()).max())
    return gaps


def held(name: str, m: Any) -> None:
    n = NETWORKS[name]()
    v2 = n.optimize.create_model(**OPTIONS[name])
    sol = m.solution.sel(scenario="base")
    for ct, variable in POWER.items():
        if variable in v2.variables:
            fix(v2, variable, sol["power"], "entity")
        if f"{ct}-{NOMINAL[ct]}" in v2.variables:
            fix(v2, f"{ct}-{NOMINAL[ct]}", m.solution["power_capacity"], "entity")
    status = n.optimize.solve_model(solver_name="highs", solver_options=SOLVER)
    target = load_baseline(name).summary["objective"]
    rel = abs(v2.objective.value - target) / abs(target)
    print(f"  v2 as listed, fixed to the flat solution: {status}, gap to {target!r}: {rel:.1e}")


def compare(name: str) -> None:
    n = dated(NETWORKS[name]())
    print(f"{name}:")
    m = solve_flat(n, PATCHES[name], list(ROWS[name]))
    n.optimize(
        solver_name="highs",
        solver_options=SOLVER,
        include_objective_constant=False,
        **OPTIONS[name],
    )
    rel = abs(m.objective.value - n.objective) / abs(n.objective)
    print(f"  flat {m.type}, v2 {n.model.type}")
    print(f"  v2 {n.objective!r} flat {m.objective.value!r} relative gap {rel:.1e}")
    print("  primal gaps", {k: f"{v:.1e}" for k, v in primal_gaps(n, m).items()})
    print("  dual gaps", {k: f"{v:.1e}" for k, v in dual_gaps(name, n, m).items()})
    print(f"  flat {m.nvars}/{m.ncons}/{m.matrices.A.nnz}", end=" ")
    print(f"v2 {n.model.nvars}/{n.model.ncons}/{n.model.matrices.A.nnz}")
    print(f"  user lines: v2 {lines(OPTIONS[name]['overrides'][0])}, flat {lines(PATCHES[name])}")
    held(name, m)


if __name__ == "__main__":
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    if sys.argv[1:] == ["refusals"]:
        refusals()
        sys.exit()
    for name in sys.argv[1:] or FEATURES["f11_groups_overrides"]:
        compare(name)
