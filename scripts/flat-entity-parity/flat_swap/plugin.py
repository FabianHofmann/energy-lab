import json
import os
import tempfile
from collections.abc import Callable, Iterator, Sequence
from typing import Any

import pandas as pd
import pytest
import xarray as xr
from pypsa._options import options
from pypsa.common import as_index
from pypsa.components.array import _from_xarray
from pypsa.descriptors import nominal_attrs
from pypsa.optimization import optimize as v2
from pypsa.optimization.common import _set_dynamic_data
from pypsa.optimization.flat import build_model, flat, open_network
from pypsa.optimization.window import SnapshotWindow

OptimizationAccessor = v2.OptimizationAccessor
ORIGINAL = {
    name: getattr(OptimizationAccessor, name)
    for name in ("__call__", "create_model", "solve_model", "assign_solution", "assign_duals")
}
CAPACITY = {"power_capacity": nominal_attrs, "energy_capacity": {"Store": "e_nom"}}
BRANCH = ("Line", "Transformer")
MULTIPORT = ("Link", "Process")
STORAGE = {"energy": {"Store": "e", "StorageUnit": "state_of_charge"}, "store_power": {"StorageUnit": "p_store"}}
EVENTS = ("status", "start_up", "shut_down", "spill", "maintenance", "maintenance_start")
LABEL_DIMS = ("entity", "committable", "maintainable", "storage")
CALLS: list[str] = []
STATE: list[str] = []
BACK: dict[int, dict[Any, Any]] = {}
DATED = os.environ.get("FLAT_SWAP_DATED") == "1"


def refuse(what: str) -> None:
    raise NotImplementedError(f"flat: {what}")


def check(
    n: Any,
    snapshots: Sequence | None,
    multi_investment_periods: bool,
    transmission_losses: Any,
    branch_outages: Any,
) -> None:
    if snapshots is not None and not as_index(n, snapshots, "snapshots").equals(n.snapshots):
        refuse("a subset of snapshots")
    if multi_investment_periods:
        refuse("multi_investment_periods")
    if transmission_losses:
        refuse("transmission_losses")
    if branch_outages is not None:
        refuse("branch_outages")
    if n.optimize.overrides._stored():
        refuse("stored overrides")


def dated(n: Any) -> Any:
    copy = n.copy()
    index = pd.date_range("2000-01-01", periods=len(n.snapshots), freq="h")
    frames = {
        (c.name, attr): frame.set_axis(index)
        for c in copy.components
        for attr, frame in c.dynamic.items()
        if not frame.empty
    }
    weightings = copy.snapshot_weightings.set_axis(index)
    copy.set_snapshots(index)
    copy.snapshot_weightings = weightings
    for (name, attr), frame in frames.items():
        copy.components[name].dynamic[attr] = frame
    BACK[id(n)] = dict(zip(index, n.snapshots, strict=True))
    CALLS.append("dated")
    return copy


def recorded(n: Any) -> Any:
    BACK.pop(id(n), None)
    plain = not isinstance(n.snapshots, pd.DatetimeIndex | pd.MultiIndex)
    return dated(n) if DATED and plain else n


def create_model(
    self: Any,
    snapshots: Sequence | None = None,
    multi_investment_periods: bool = False,
    transmission_losses: Any = False,
    linearized_unit_commitment: bool = False,
    consistency_check: bool = True,
    include_objective_constant: bool | None = None,
    committable_big_m: float | None = None,
    meshed_thresholds: Sequence[int] | None = None,
    piecewise_options: list | None = None,
    cycle_basis_method: str = "bfs-refined",
    objective_scaling: float = 1.0,
    *,
    branch_outages: Any = None,
    overrides: Sequence | None = None,
    include_expressions: bool = False,
    **kwargs: Any,
) -> Any:
    n = self._n
    CALLS.append("create_model")
    check(n, snapshots, multi_investment_periods, transmission_losses, branch_outages)
    n._multi_invest = 0
    n._committable_big_m = committable_big_m
    if consistency_check:
        n.consistency_check()
    include = v2._resolve_include_objective_constant(include_objective_constant)
    v2._warn_meshed_thresholds(meshed_thresholds, kwargs)
    v2._check_snapshot_index()
    spec = flat(
        linearized_unit_commitment=bool(linearized_unit_commitment),
        piecewise_options=v2._piecewise_options(piecewise_options),
        overrides=list(overrides or ()),
    )
    n._optimize_window = SnapshotWindow.build(n, n.snapshots)
    n._model = None
    model_kwargs = {**options.params.optimize.model_kwargs, **kwargs}
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as folder:
        record = open_network(recorded(n), f"{folder}/r", spec)
        n._model = build_model(
            record,
            spec,
            committable_big_m=committable_big_m,
            risk_preference=n.risk_preference,
            **model_kwargs,
        )
    v2._set_objective_constant(n, include)
    return n.model


def guarded(name: str) -> Callable[..., Any]:
    def method(self: Any, *args: Any, extra_functionality: Callable | None = None, **kwargs: Any) -> Any:
        if extra_functionality is not None:
            refuse("extra_functionality")
        CALLS.append(name)
        return ORIGINAL[name](self, *args, **kwargs)

    return method


def by_name(da: xr.DataArray, c: Any) -> xr.DataArray | None:
    dim = next(d for d in da.dims if d in LABEL_DIMS)
    names = c.names.intersection(da.indexes[dim])
    if names.empty:
        return None
    return da.sel({dim: names}).rename({dim: "name"})


def put(n: Any, c: Any, attr: str, da: xr.DataArray) -> None:
    da = by_name(da, c)
    if da is None:
        return
    back = BACK.get(id(n))
    if back and "snapshot" in da.dims:
        da = da.assign_coords(snapshot=[back[t] for t in da.indexes["snapshot"]])
    values = _from_xarray(da, c)
    if "snapshot" in da.dims:
        _set_dynamic_data(n, c.name, attr, values)
    else:
        c.static.update(values.replace(-0.0, 0.0).rename(attr), overwrite=True)


def components(n: Any) -> Iterator[Any]:
    return (c for c in n.components if not c.static.empty)


def ports(n: Any, m: Any) -> None:
    arrival = m.expressions["arrival"].solution
    entity = arrival.coords["connection.entity"].to_numpy()
    port = arrival.coords["connection.port"].to_numpy()
    base = arrival.drop_vars(["connection.entity", "connection.port"])
    for c in components(n):
        if c.name not in MULTIPORT:
            continue
        for i in sorted(set(port)):
            at = port == i
            da = -base.isel(connection=at).assign_coords(connection=entity[at])
            put(n, c, f"p{i}", da.rename(connection="entity"))
        for i in c.ports:
            attr = f"p{i}"
            if attr in c.dynamic and not c.dynamic[attr].empty:
                c.dynamic[attr] = c.dynamic[attr].fillna(0.0)


def assign_solution(self: Any) -> None:
    n = self._n
    m = n.model
    sol = m.solution
    if not n.c.transformers.empty:
        setpoint = n.get_switchable_as_dense("Transformer", "phase_shift", self._window.network_index)
        _set_dynamic_data(n, "Transformer", "phase_shift_opt", setpoint)
    for c in components(n):
        if "power" in sol:
            if c.name in BRANCH:
                put(n, c, "p0", sol["power"])
                put(n, c, "p1", -sol["power"])
            elif c.name == "StorageUnit":
                put(n, c, "p_dispatch", sol["power"])
            elif c.name != "Load":
                put(n, c, "p", sol["power"])
        for variable, attrs in CAPACITY.items():
            if variable in sol and c.name in attrs:
                put(n, c, f"{attrs[c.name]}_opt", sol[variable])
        for variable, attrs in STORAGE.items():
            if variable in sol and c.name in attrs:
                put(n, c, attrs[c.name], sol[variable])
        for variable in EVENTS:
            if variable in sol and variable in c.defaults.index:
                put(n, c, variable, sol[variable])
    ports(n, m)
    for c_name, attr in nominal_attrs.items():
        c = n.components[c_name]
        fix_i = c.fixed
        if n.has_scenarios:
            fix_i = pd.MultiIndex.from_product([n.scenarios, fix_i])
        if not fix_i.empty:
            c.static.loc[fix_i, f"{attr}_opt"] = c.static.loc[fix_i, attr]
    storage_units = n.c.storage_units
    if not storage_units.empty:
        sns = self._window.network_index
        for attr in ("p_dispatch", "p_store"):
            if storage_units.dynamic[attr].empty:
                _set_dynamic_data(n, "StorageUnit", attr, pd.DataFrame(index=sns))
        dispatch = storage_units.dynamic["p_dispatch"].fillna(0.0)
        store = storage_units.dynamic["p_store"].fillna(0.0)
        storage_units.dynamic["p_store"] = store
        storage_units.dynamic["p"] = dispatch - store
    stores = n.c.stores
    if not stores.empty:
        p = stores.dynamic["p"]
        stores.dynamic["p_store"] = -p.clip(upper=0)
        stores.dynamic["p_dispatch"] = p.clip(lower=0)
    n._objective = m.objective.value


def assign_duals(self: Any, assign_all_duals: bool = False) -> None:
    n = self._n
    m = n.model
    if not m.constraints or all("dual" not in con for _, con in m.constraints.items()):
        return
    duals = m.constraints.dual
    if "nodal_balance" in duals:
        put(n, n.c.buses, "marginal_price", duals["nodal_balance"].rename(bus="entity"))
    found = [duals[k] for k in ("global_constraint_upper", "global_constraint_lower", "global_constraint_fix") if k in duals]
    if found and not n.c.global_constraints.static.empty:
        mu = found[0]
        for other in found[1:]:
            mu = mu.fillna(other)
        put(n, n.c.global_constraints, "mu", mu.rename(global_constraint="entity"))


def install() -> None:
    OptimizationAccessor.create_model = create_model
    OptimizationAccessor.__call__ = guarded("__call__")
    OptimizationAccessor.solve_model = guarded("solve_model")
    OptimizationAccessor.assign_solution = assign_solution
    OptimizationAccessor.assign_duals = assign_duals


LOG = os.environ.get("FLAT_SWAP_LOG")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("filterwarnings", "ignore::linopy.EvolvingAPIWarning")
    install()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None) -> Iterator[None]:
    CALLS.clear()
    STATE.clear()
    yield
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps({"test": item.nodeid, "calls": CALLS.count("create_model"), "dated": "dated" in CALLS, "outcome": outcome()}) + "\n")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo) -> Iterator[None]:
    outcome = yield
    report = outcome.get_result()
    STATE.append(report.outcome)
    if LOG and report.failed:
        text = str(call.excinfo.value) if call.excinfo else ""
        kind = call.excinfo.typename if call.excinfo else ""
        with open(LOG, "a") as f:
            f.write(json.dumps({"test": item.nodeid, "when": report.when, "error": kind, "message": text[:400], "where": where(call)}) + "\n")


def outcome() -> str:
    if "failed" in STATE:
        return "failed"
    return "skipped" if "skipped" in STATE else "passed"


def where(call: pytest.CallInfo) -> str:
    if not call.excinfo:
        return ""
    entries = [e for e in call.excinfo.traceback if "repos/" in str(e.path)]
    return f"{entries[-1].path}:{entries[-1].lineno + 1}" if entries else ""

