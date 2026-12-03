"""Can the direct DuckDB path beat pandas? The old paths and the new variants in one sweep.

    uv run python experiments/spec-on-record-fast/sweep.py check
    uv run python experiments/spec-on-record-fast/sweep.py sweep [--runs 3] [--work DIR] [--paths F G]
    uv run python experiments/spec-on-record-fast/sweep.py report
    uv run python experiments/spec-on-record-fast/sweep.py budget STORE [--paths C E]
    uv run python experiments/spec-on-record-fast/sweep.py profile BUSES SNAPSHOTS [--out DIR] [--paths E]

Paths, named as the report `experiments/spec-on-record.md` names them (the
old harness's names in brackets):

- A (A): network in memory, the reference.
- B (A'): the whole record read into pandas, then the build.
- C (B): lazy network, every key through pandas.
- D (C): C inside `direct()`.
- E (C2): C inside `direct(expand=False)`.
- F, ...: the new variants, `NEW` below.

`sweep`, `report`, `profile` and `summarise` are the old harness's, run over
these paths and writing to this directory. `budget` times the steps of one
build by wall clock, exclusive of the steps nested in them.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
OLD_DIR = HERE.parent / "spec-on-record"
OLD_NAMES = {"A": "A", "B": "A'", "C": "B", "D": "C", "E": "C2"}
NEW: dict[str, dict[str, Any]] = {
    "F": {"expand": False, "default": "grid"},
    "G": {"expand": False, "dense": True},
    "H": {"expand": False, "dense": True, "probe": True},
}
PATHS = ("B", "C", "D", "E", *NEW, "A")

_spec = importlib.util.spec_from_file_location("old_sweep", OLD_DIR / "sweep.py")
old = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(old)
old_load, old_build = old.load, old.build


def load(path: str, buses: int, snapshots: int, density: str, store: Path) -> Any:
    return old_load(OLD_NAMES.get(path, "B"), buses, snapshots, density, store)


def build(path: str, n: Any) -> None:
    from pypsa.optimization.spec.record import direct

    if path not in NEW:
        old_build(OLD_NAMES[path], n)
        return
    with direct(**NEW[path]):
        n.optimize.create_model(consistency_check=False)


old.__file__ = __file__
old.OUT = HERE / "sweep.json"
old.PATHS = PATHS
old.load = load
old.build = build


def check(buses: int, snapshots: int) -> None:
    """Assert that every path builds the model A builds, at every density."""
    old.quiet()
    old.imports()
    from linopy.testing import assert_model_equal
    from synthetic import DENSITIES, network

    tmp = Path(tempfile.mkdtemp())
    for density in DENSITIES:
        a = network(buses, snapshots, density)
        a.export_to_datarecord(tmp / density)
        a.optimize.create_model(consistency_check=False)
        for path in PATHS[:-1]:
            n, _ = load(path, buses, snapshots, density, tmp / density)
            build(path, n)
            assert_model_equal(a.model, n.model)
            print(f"{density}: A == {path}", flush=True)
    shutil.rmtree(tmp)


STEPS = {
    "check()": ("pypsa.optimization.spec.build", "check"),
    "calculate_dependent_values": (
        "pypsa.networks",
        "Network.calculate_dependent_values",
    ),
    "spec render": ("pypsa.optimization.spec.build", "build_spec"),
    "lazy.static (pandas)": (
        "pypsa.network.io.datarecord.lazy",
        "RecordSource.static",
    ),
    "lazy.dynamic (pandas)": (
        "pypsa.network.io.datarecord.lazy",
        "RecordSource.dynamic",
    ),
    "NetworkSources keys (pandas)": (
        "pypsa.optimization.spec.sources",
        "NetworkSources.__getitem__",
    ),
    "direct: refusal": ("pypsa.optimization.spec.record", "RecordSources.refusal"),
    "direct: build the query": (
        "pypsa.optimization.spec.record",
        "RecordSources.__getitem__",
    ),
    "direct: run the query, to polars": ("linopy.spec.attach", "_as_frame"),
    "direct: linopy table ingest": ("linopy.spec.attach", "_from_table"),
    "direct: linopy grid": ("linopy.spec.attach", "_on_grid"),
    "linopy from_spec, the rest": ("linopy.model", "Model.from_spec"),
    "relabel, scale, split": ("pypsa.optimization.spec.build", "split_by_label"),
}


class Budget:
    """Wall-clock seconds per step, exclusive of the steps nested in it."""

    def __init__(self) -> None:
        self.own: Counter[str] = Counter()
        self.calls: Counter[str] = Counter()
        self.stack: list[list[Any]] = []

    def wrap(self, step: str, module: str, qualname: str) -> None:
        holder: Any = importlib.import_module(module)
        *parents, name = qualname.split(".")
        for p in parents:
            holder = getattr(holder, p)
        f = getattr(holder, name)

        def timed(*args: Any, **kwargs: Any) -> Any:
            frame = [step, time.perf_counter(), 0.0]
            self.stack.append(frame)
            try:
                return f(*args, **kwargs)
            finally:
                self.stack.pop()
                took = time.perf_counter() - frame[1]
                self.own[step] += took - frame[2]
                self.calls[step] += 1
                if self.stack:
                    self.stack[-1][2] += took

        setattr(holder, name, timed)


def budget(path: str, store: Path, steps: dict[str, tuple[str, str]]) -> dict[str, Any]:
    old.quiet()
    old.imports()
    b = Budget()
    for step, (module, qualname) in steps.items():
        b.wrap(step, module, qualname)
    t0 = time.perf_counter()
    n, open_s = load(path, 0, 0, "series", store)
    t1 = time.perf_counter()
    build(path, n)
    total = time.perf_counter() - t0
    rows = {"open": [open_s, 1], **{s: [b.own[s], b.calls[s]] for s in steps}}
    rows["load after open"] = [t1 - t0 - open_s, 1]
    rows["create_model, the rest"] = [total - sum(v[0] for v in rows.values()), 1]
    rows["total"] = [total, 1]
    return rows


def budgets(store: Path, paths: list[str]) -> None:
    out = {p: old.spawn(["_budget", p, str(store)]) for p in paths}
    failed = {p: r for p, r in out.items() if "error" in r}
    if failed:
        raise RuntimeError(failed)
    (HERE / f"budget-{store.name}.json").write_text(json.dumps(out, indent=1) + "\n")
    print("| step | " + " | ".join(f"{p} s (calls)" for p in paths) + " |")
    print("|" + " --- |" * (1 + len(paths)))
    for step in next(iter(out.values())):
        cells = [f"{out[p][step][0]:.2f} ({out[p][step][1]})" for p in paths]
        print(f"| {step} | " + " | ".join(cells) + " |")


def main() -> None:
    cmd = sys.argv[1]
    if cmd == "_budget":
        print(json.dumps(budget(sys.argv[2], Path(sys.argv[3]), STEPS)))
    elif cmd == "budget":
        paths = (
            sys.argv[sys.argv.index("--paths") + 1 :]
            if "--paths" in sys.argv
            else ["C", "E"]
        )
        budgets(Path(sys.argv[2]), paths)
    elif cmd == "check":
        size = [int(x) for x in sys.argv[2:4]] or [10, 48]
        check(*size)
    else:
        old.main()


if __name__ == "__main__":
    main()
