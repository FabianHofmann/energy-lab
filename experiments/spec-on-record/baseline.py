"""Step 1: build each spec case in memory and from a lazily opened record, and compare.

Run from the workspace root:
    uv run python experiments/spec-on-record/baseline.py [--no-check] [case ...]
"""

from __future__ import annotations

import inspect
import json
import sys
import tempfile
import traceback
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "repos/PyPSA/test"))

import pypsa  # noqa: E402
from _cases import CASES  # noqa: E402
from linopy.testing import assert_model_equal  # noqa: E402
from pypsa.network.io.datarecord.lazy import RecordSource  # noqa: E402
from pypsa.optimization.optimize import OptimizationAccessor  # noqa: E402

PYPSA = str(ROOT / "repos/PyPSA/pypsa")
PLUMBING = ("/components/", "/network/io/", "/definitions/structures.py")

loads: list[tuple[str, str, str]] = []
watching: list[RecordSource] = []


def caller() -> str:
    """The first frame in pypsa outside the data plumbing: who asked for the data."""
    for f in inspect.stack()[2:]:
        if f.filename.startswith(PYPSA) and not any(p in f.filename for p in PLUMBING):
            return f"{f.filename.removeprefix(PYPSA + '/')}:{f.function}"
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

CHECK = "--no-check" not in sys.argv
results: dict[str, dict] = {}
current: list[str] = []


def hooked(name: str):
    original = getattr(OptimizationAccessor, name)

    def run(self, *args, **kwargs):
        if getattr(self, "_in_hook", False):
            return original(self, *args, **kwargs)
        n = self._n
        path = Path(tempfile.mkdtemp()) / "record"
        n.export_to_datarecord(path)
        lazy = pypsa.Network(path)
        self._in_hook = True
        try:
            mem_kwargs = kwargs if CHECK or name != "__call__" else {**kwargs, "consistency_check": False}
            out = original(self, *args, **mem_kwargs)
        finally:
            self._in_hook = False
        entry = results.setdefault(current[0], {})
        watching[:] = [c._source for c in lazy.components if isinstance(c._source, RecordSource)]
        loads.clear()
        try:
            lazy.optimize._in_hook = True
            if CHECK is False and name == "__call__":
                kwargs = {**kwargs, "consistency_check": False}
            getattr(lazy.optimize, name)(*args, **kwargs)
            assert_model_equal(n.model, lazy.model)
            entry["model"] = "equal"
        except Exception as e:  # noqa: BLE001
            entry["model"] = f"{type(e).__name__}: {str(e)[:300]}"
            entry["trace"] = traceback.format_exc()[-1500:]
        entry["objective"] = [n.objective, getattr(lazy, "objective", None)]
        entry["loads"] = [list(t) for t in loads]
        watching.clear()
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
        by_caller = Counter(c for _, _, c in r.get("loads", []))
        kinds = Counter(k for k, _, _ in r.get("loads", []))
        print(f"{case}: {r.get('model', r.get('case'))} | loads {dict(kinds)} {dict(by_caller)}", flush=True)
    out = ROOT / f"experiments/spec-on-record/baseline{'' if CHECK else '-nocheck'}.json"
    out.write_text(json.dumps(results, indent=1, default=str))
