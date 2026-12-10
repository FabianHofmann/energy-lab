"""Where the build time of each route goes.

``profile`` runs one route once under ``cProfile`` and writes its stats.
``phases`` runs one variant once with timers wrapped around the spec
builder's steps and prints exclusive seconds per step and per declaration.
``time`` runs each variant in fresh processes and prints the median.

Variants: ``v2`` (``n.optimize.create_model()``), ``flat`` (``Model.from_spec``
of the flat route), ``flat-noexpr`` (``expressions=False``), ``flat-static``
(the parameters that repeat a static value per snapshot declared and fed
without ``snapshot``) and ``flat-static-noexpr``. Route ``write`` is
``open_network``: ``n.to_datarecord()`` plus writing the working record.
"""

from __future__ import annotations

import argparse
import cProfile
import functools
import gc
import json
import os
import pstats
import statistics
import subprocess
import sys
import tempfile
import time
import warnings
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
VARIANTS = ("v2", "flat", "flat-noexpr", "flat-static", "flat-static-noexpr")
STATIC = (
    "efficiency",
    "marginal_cost",
    "efficiency_dispatch",
    "efficiency_store",
    "s_max_pu",
    "p_min_pu",
)


def emit(record: dict[str, Any]) -> None:
    print(json.dumps(record), flush=True)


def static_spec(spec: Any, read: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    import duckdb

    data = spec.to_dict()
    read = dict(read)
    for name in STATIC:
        if name not in read:
            continue
        declared = data["parameters"][name]
        dims = [d for d in declared["dims"] if d != "snapshot"]
        declared["dims"] = dims
        con = duckdb.connect()
        con.register("t", read[name])
        keys = ", ".join(
            c for c in read[name].column_names if c not in ("snapshot", name)
        )
        ((varying,),) = con.sql(
            f"SELECT count(*) FROM (SELECT {keys} FROM t GROUP BY ALL HAVING count(DISTINCT {name}) > 1)"
        ).fetchall()
        if varying:
            raise ValueError(f"{name} varies over snapshots at {varying} keys")
        read[name] = con.sql(
            f"SELECT {keys}, any_value({name}) AS {name} FROM t GROUP BY ALL"
        ).arrow()
    return relaxed(data), read


def relaxed(data: dict[str, Any]) -> Any:
    import re

    import mathspec
    from mathspec.errors import DimensionError

    while True:
        try:
            return mathspec.to_spec(data)
        except DimensionError as error:
            found = re.search(
                r"Named expression '(\w+)': dims: gives \['snapshot'\]", str(error)
            )
            if not found:
                raise
            declared = data["expressions"][found.group(1)]
            declared["dims"] = [d for d in declared["dims"] if d != "snapshot"]


def prepared(variant: str, nodes: int, snapshots: int, tmp: str) -> Callable[[], Any]:
    from proxy import proxy

    n = proxy(nodes, snapshots, seed=0)
    if variant == "v2":
        return n.optimize.create_model
    if variant == "write":
        from pypsa.optimization.flat import open_network

        return lambda: open_network(n, str(Path(tmp) / "record"))
    from linopy import Model
    from pypsa.optimization.flat import contract, open_network, sources
    from pypsa.optimization.flat.record import as_one_scenario

    record = open_network(n, str(Path(tmp) / "record"))
    as_one_scenario(record)
    spec = contract(record.schema)
    read = sources(record, spec)
    if "static" in variant:
        spec, read = static_spec(spec, read)
    expressions = "noexpr" not in variant
    return lambda: Model.from_spec(spec, read, expressions=expressions)


class Probe:
    def __init__(self) -> None:
        self.stack: list[list[Any]] = []
        self.exclusive: dict[tuple[str, str], float] = defaultdict(float)
        self.calls = 0
        self.mark = 0.0
        self.declarations: list[tuple[str, str, float]] = []
        self.saved: list[tuple[Any, str, Any]] = []

    def wrap(self, owner: Any, attr: str, label: str, marks: bool = False) -> None:
        func = getattr(owner, attr)
        self.saved.append((owner, attr, func))
        probe = self

        @functools.wraps(func)
        def inner(*args: Any, **kwargs: Any) -> Any:
            probe.calls += 1
            if marks:
                probe.mark = time.perf_counter()
            probe.stack.append([label, 0.0])
            start = time.perf_counter()
            try:
                return func(*args, **kwargs)
            finally:
                now = time.perf_counter()
                seconds = now - start
                _, child = probe.stack.pop()
                top = probe.stack[0][0] if probe.stack else label
                probe.exclusive[(top, label)] += seconds - child
                if probe.stack:
                    probe.stack[-1][1] += seconds
                if label.startswith("add_") and "name" in kwargs:
                    probe.declarations.append(
                        (label, str(kwargs["name"]), now - probe.mark)
                    )
                    probe.mark = now

        setattr(owner, attr, inner)

    def restore(self) -> None:
        for owner, attr, func in reversed(self.saved):
            setattr(owner, attr, func)


@contextmanager
def probed(variant: str) -> Iterator[Probe]:
    import linopy
    import linopy.spec.api as api
    import linopy.spec.builder as builder
    from linopy.spec.attach import Attached

    probe = Probe()
    if variant == "v2":
        import pypsa.optimization.optimize as optimize
        import pypsa.optimization.spec.build as spec_build
        from pypsa import Network
        from pypsa.optimization.spec.sources import SpecSources

        probe.wrap(optimize, "build_model", "v2_build_model")
        probe.wrap(
            optimize,
            "define_nominal_constraints_per_bus_carrier",
            "nominal_per_bus_carrier",
        )
        probe.wrap(optimize, "_set_objective_constant", "objective_constant")
        for name in ("check", "build_spec", "relabel", "scale", "split_by_label"):
            probe.wrap(spec_build, name, name)
        probe.wrap(Network, "calculate_dependent_values", "dependent_values")
        probe.wrap(SpecSources, "__init__", "sources_init")
    probe.wrap(linopy.Model, "from_spec", "from_spec")
    probe.wrap(api, "_normalized", "parse")
    probe.wrap(api, "attach", "attach")
    probe.wrap(Attached, "read", "read")
    for name in ("_variables", "_constraints", "_expressions"):
        probe.wrap(builder, name, name.strip("_"), marks=True)
    for name in ("_check_assumptions", "_sos", "_objective"):
        probe.wrap(builder, name, name.strip("_"))
    probe.wrap(builder, "evaluate_where", "where")
    probe.wrap(builder, "as_linopy_mask", "mask")
    probe.wrap(builder, "refuse_holes", "refuse_holes")
    for name in (
        "add_variables",
        "add_constraints",
        "add_objective",
        "add_expressions",
    ):
        probe.wrap(linopy.Model, name, name)
    try:
        yield probe
    finally:
        probe.restore()


def cells(model: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for kind in ("variables", "constraints"):
        group = getattr(model, kind)
        rows = []
        for name in group:
            labels = group[name].labels
            rows.append((name, int(labels.size), int((labels != -1).sum())))
        out[kind] = rows
    held = model.expressions if hasattr(model, "expressions") else {}
    out["expressions_gib"] = sum(held[k].data.nbytes for k in held) / 2**30
    return out


def child(args: argparse.Namespace) -> None:
    warnings.filterwarnings("ignore")
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        run = prepared(args.variant, args.nodes, args.snapshots, tmp)
        gc.collect()
        if args.mode == "profile":
            profiler = cProfile.Profile()
            start = time.perf_counter()
            profiler.enable()
            run()
            profiler.disable()
            emit({"variant": args.variant, "s": time.perf_counter() - start})
            profiler.dump_stats(args.stats)
            return
        if args.mode == "phases":
            with probed(args.variant) as probe:
                start = time.perf_counter()
                model = run()
                seconds = time.perf_counter() - start
            emit({"variant": args.variant, "s": seconds, "calls": probe.calls})
            emit(
                {
                    "exclusive": [
                        [*k, v]
                        for k, v in sorted(
                            probe.exclusive.items(), key=lambda kv: -kv[1]
                        )
                    ]
                }
            )
            emit({"declarations": sorted(probe.declarations, key=lambda d: -d[2])})
            emit({"cells": cells(model)})
            return
        start = time.perf_counter()
        model = run()
        emit(
            {
                "variant": args.variant,
                "s": time.perf_counter() - start,
                "variables": int(model.nvars),
                "constraints": int(model.ncons),
            }
        )


def top(stats_path: str, count: int) -> None:
    stats = pstats.Stats(stats_path)
    stats.sort_stats("cumulative").print_stats(count)


def timing(args: argparse.Namespace) -> None:
    for variant in args.variants:
        runs = []
        for _ in range(args.repeat):
            out = subprocess.run(
                [
                    sys.executable,
                    __file__,
                    "--child",
                    "--mode",
                    "time",
                    "--variant",
                    variant,
                    "--nodes",
                    str(args.nodes),
                    "--snapshots",
                    str(args.snapshots),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            runs.append(json.loads(out.stdout.strip().splitlines()[-1]))
        seconds = [r["s"] for r in runs]
        emit({**runs[0], "s": statistics.median(seconds), "runs": seconds})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode", choices=("profile", "phases", "time", "top"), default="time"
    )
    parser.add_argument("--variant", choices=(*VARIANTS, "write"))
    parser.add_argument("--variants", nargs="+", default=list(VARIANTS))
    parser.add_argument("--nodes", type=int, default=37)
    parser.add_argument("--snapshots", type=int, default=8760)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--stats", default="build.prof")
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--child", action="store_true")
    args = parser.parse_args()
    if args.mode == "top":
        top(args.stats, args.count)
    elif args.child or args.mode in ("profile", "phases"):
        child(args)
    else:
        timing(args)


if __name__ == "__main__":
    main()
