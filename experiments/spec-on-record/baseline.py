"""Step 1: build each spec case in memory and from a lazily opened record, and compare.

Run from the workspace root:
    uv run python experiments/spec-on-record/baseline.py [--no-check] [case ...]

WORKAROUND: a record keeps a datetime snapshot axis, and neither PyPSA nor datarecord
relabels integer snapshots while keeping the data (`set_snapshots` reindexes). The hook
relabels integer snapshot labels (the `timestep` level of a multi-period network) to
hourly datetimes from `EPOCH`, in place, before it exports and builds. The lazy network
opens from that export, so both builds see the same labels.
"""

from __future__ import annotations

import inspect
import json
import sys
import tempfile
import traceback
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "repos/PyPSA/test"))

import pypsa  # noqa: E402
from _cases import CASES  # noqa: E402
from linopy.testing import assert_model_equal  # noqa: E402
from pypsa.network.io.datarecord.lazy import RecordSource  # noqa: E402
from pypsa.optimization.optimize import OptimizationAccessor  # noqa: E402

PYPSA = str(ROOT / "repos/PyPSA/pypsa")
PLUMBING = ("/components/", "/network/io/", "/definitions/structures.py")
EPOCH = pd.Timestamp("2000-01-01")

loads: list[tuple[str, str, str]] = []
watching: list[RecordSource] = []


def caller() -> str:
    """The first frame in pypsa outside the data plumbing: who asked for the data."""
    for f in inspect.stack()[2:]:
        if f.filename.startswith(PYPSA) and not any(p in f.filename for p in PLUMBING):
            return f"{f.filename.removeprefix(PYPSA + '/')}:{f.lineno}:{f.function}"
    return "outside pypsa"


def watch(method: str) -> None:
    original = getattr(RecordSource, method)

    def wrapped(self, ctype, *args):
        if self in watching:
            loads.append((method, f"{ctype.name}.{args[0]}" if args else ctype.name, caller()))
        return original(self, ctype, *args)

    setattr(RecordSource, method, wrapped)


for m in ("static", "dynamic", "piecewise"):
    watch(m)


def stamped(labels: pd.Index) -> pd.Index:
    """WORKAROUND: integer snapshot labels as hourly datetimes from `EPOCH`; other labels unchanged."""
    if isinstance(labels, pd.MultiIndex):
        level = labels.names.index("timestep") if "timestep" in labels.names else labels.nlevels - 1
        out = labels.set_levels(stamped(labels.levels[level]), level=level)
        out.name = labels.name
        return out
    if not pd.api.types.is_integer_dtype(labels):
        return labels
    return pd.DatetimeIndex(EPOCH + pd.to_timedelta(labels, unit="h"), name=labels.name)


def stamped_arg(snapshots: Any) -> Any:
    """WORKAROUND: the `snapshots` argument of an optimize call, relabelled as `stamped` does."""
    if isinstance(snapshots, pd.Index):
        return stamped(snapshots)
    if isinstance(snapshots, (int, tuple)):
        return stamped(pd.Index([snapshots]))[0]
    return stamped(pd.Index(snapshots))


def relabel_snapshots(n: pypsa.Network) -> bool:
    """WORKAROUND: relabel integer snapshots of `n` in place, keeping all data; True if it did."""
    sns = n.snapshots
    axis = sns.get_level_values("timestep") if isinstance(sns, pd.MultiIndex) else sns
    if not pd.api.types.is_integer_dtype(axis):
        return False
    n._snapshots_data.index = stamped(n._snapshots_data.index)
    for c in n.components:
        for frame in c.dynamic.values():
            frame.index = stamped(frame.index)
    return True


def held(source: RecordSource) -> dict[str, list[str]]:
    """Component types in the record (axis types included) and the series it holds, as `RecordSource.dynamic` sees them."""
    types = sorted(source.types())
    series = [
        f"{t}.{attr}"
        for t in types
        for attr, (_, flags) in source._attributes(t)[1].items()
        if "snapshot" in flags.varies
    ]
    return {"types": types, "series": series}


CHECK = "--no-check" not in sys.argv
results: dict[str, dict] = {}
current: list[str] = []


def hooked(name: str):
    original = getattr(OptimizationAccessor, name)

    def run(self, *args, **kwargs):
        if getattr(self, "_in_hook", False):
            return original(self, *args, **kwargs)
        n = self._n
        bound = inspect.signature(original).bind(self, *args, **kwargs)
        call = bound.arguments
        entry = results.setdefault(current[0], {})
        entry["relabelled"] = relabel_snapshots(n)
        if entry["relabelled"] and call.get("snapshots") is not None:
            call["snapshots"] = stamped_arg(call["snapshots"])
        if not CHECK and name == "__call__":
            call["consistency_check"] = False
        if not CHECK and name == "optimize_security_constrained":
            given = call.get("model_kwargs") or pypsa.options.params.optimize.model_kwargs
            call["model_kwargs"] = {**given, "consistency_check": False}
        args, kwargs = bound.args[1:], bound.kwargs
        path = Path(tempfile.mkdtemp()) / "record"
        n.export_to_datarecord(path)
        lazy = pypsa.Network(path)
        self._in_hook = True
        try:
            out = original(self, *args, **kwargs)
        finally:
            self._in_hook = False
        sources = {id(c._source): c._source for c in lazy.components if isinstance(c._source, RecordSource)}
        watching[:] = list(sources.values())
        loads.clear()
        try:
            lazy.optimize._in_hook = True
            getattr(lazy.optimize, name)(*args, **kwargs)
            assert_model_equal(n.model, lazy.model)
            entry["model"] = "equal"
        except Exception as e:  # noqa: BLE001
            entry["model"] = f"{type(e).__name__}: {str(e)[:300]}"
            entry["trace"] = traceback.format_exc()[-1500:]
        entry["objective"] = [n.objective, getattr(lazy, "objective", None)]
        entry["loads"] = [list(t) for t in loads]
        watching.clear()
        entry["held"] = held(next(iter(sources.values()))) if sources else None
        return out

    setattr(OptimizationAccessor, name, run)


hooked("__call__")
hooked("optimize_security_constrained")

if __name__ == "__main__":
    names = [a for a in sys.argv[1:] if not a.startswith("--")] or list(CASES)
    pypsa.options.params.optimize.formulation = "spec"
    for case in names:
        current[:] = [case]
        try:
            CASES[case]()
        except Exception as e:  # noqa: BLE001
            results.setdefault(case, {})["case"] = f"{type(e).__name__}: {e}"[:300]
        r = results.get(case, {})
        kinds = Counter(k for k, _, _ in r.get("loads", []))
        h = r.get("held") or {"types": [], "series": []}
        read = {what for k, what, _ in r.get("loads", []) if k == "dynamic"} & set(h["series"])
        counts = f"types {len(h['types'])} series {len(h['series'])} read {len(read)}"
        print(f"{case}: {r.get('model', r.get('case'))} | loads {dict(kinds)} | held {counts}", flush=True)
    out = ROOT / f"experiments/spec-on-record/baseline{'' if CHECK else '-nocheck'}.json"
    out.write_text(json.dumps(results, indent=1, default=str))
