"""
Time and memory of building the model of a proxy network, by route.

Route ``v2`` builds with ``n.optimize.create_model()``; route ``flat`` writes
the network as a datarecord, reads its Arrow tables and builds with
``Model.from_spec``. Each repeat runs in a fresh child process, watched by the
parent, which kills it when its RSS passes ``--cap-gib`` or the machine's
available memory drops below ``--floor-gib`` and records ``status: "oom"``.

Per phase: wall seconds, ``VmRSS`` before, peak RSS (``VmHWM`` after a reset
through ``/proc/self/clear_refs``) and held RSS (``VmRSS`` after
``gc.collect()``). The flat ``tables`` phase is split into the record edits
(``prepare()``), datarecord's ``tables()`` and the route-derived tables
(``derived()``). Route ``profile`` times each query of ``tables()`` apart, with
its rows, bytes and distinct rows without ``snapshot``/``scenario``, and counts
the derived DuckDB queries; it records no memory. ``--check`` solves both
routes with HiGHS and compares objectives.

    uv run python scripts/flat-entity-parity/measure.py --route v2 --nodes 37 \\
        --snapshots 8760 --repeat 3 --out scripts/flat-entity-parity/results/measure.jsonl
    uv run python scripts/flat-entity-parity/measure.py --summary \\
        --out scripts/flat-entity-parity/results/measure.jsonl
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[1]
REPOS = ("mathspec", "linopy", "datarecord", "PyPSA")
MIB = 2**20
GIB = 2**30
POLL_S = 0.1


def proc_kib(path: str, key: str) -> int:
    for line in Path(path).read_text().splitlines():
        if line.startswith(f"{key}:"):
            return int(line.split()[1])
    raise RuntimeError(f"no {key} in {path}")


def rss(key: str) -> float:
    return proc_kib("/proc/self/status", key) * 1024 / MIB


def emit(record: dict[str, Any]) -> None:
    print(json.dumps(record), flush=True)


@contextmanager
def phase(name: str) -> Iterator[None]:
    gc.collect()
    before = rss("VmRSS")
    Path("/proc/self/clear_refs").write_text("5")
    start = time.perf_counter()
    yield
    seconds = time.perf_counter() - start
    peak = rss("VmHWM")
    gc.collect()
    emit(
        {
            "phase": name,
            "s": seconds,
            "before_mib": before,
            "peak_mib": peak,
            "held_mib": rss("VmRSS"),
        }
    )


def nonzeros(model: Any) -> int:
    total = 0
    for name in model.constraints:
        con = model.constraints[name]
        total += int(((con.vars != -1) & (con.labels != -1) & (con.coeffs != 0)).sum())
    return total


def size(model: Any) -> None:
    emit(
        {
            "variables": int(model.nvars),
            "constraints": int(model.ncons),
            "nonzeros": nonzeros(model),
        }
    )


@contextmanager
def timed(split: dict[str, float]) -> Iterator[None]:
    import pypsa.optimization.flat.record as module

    names = ["tables", *DERIVED]
    saved = {name: getattr(module, name) for name in names}

    def wrap(name: str, func: Callable[..., Any]) -> Callable[..., Any]:
        def inner(*args: Any, **kwargs: Any) -> Any:
            start = time.perf_counter()
            out = func(*args, **kwargs)
            key = (
                "tables"
                if name == "tables"
                else "prepare"
                if name in PREPARE
                else "derived"
            )
            split[key] = split.get(key, 0.0) + time.perf_counter() - start
            return out

        return inner

    for name, func in saved.items():
        setattr(module, name, wrap(name, func))
    try:
        yield
    finally:
        for name, func in saved.items():
            setattr(module, name, func)


PREPARE = ("as_one_scenario", "as_subsets", "as_members")
DERIVED = (
    *PREPARE,
    "committed",
    "cycles",
    "as_cycles",
    "delays",
    "positions",
    "windows",
    "maintenance_windows",
    "limits",
    "switched",
    "curve_values",
)


def v2(n: Any) -> None:
    with phase("build"):
        model = n.optimize.create_model()
    size(model)


def flat(n: Any) -> None:
    from linopy import Model
    from pypsa.optimization.flat import contract, open_network, sources
    from pypsa.optimization.flat.record import as_one_scenario

    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        with phase("write_record"):
            record = open_network(n, str(Path(tmp) / "record"))
            as_one_scenario(record)
        split: dict[str, float] = {}
        with phase("tables"), timed(split):
            spec = contract(record.schema)
            read = sources(record, spec)
        emit({"split": split})
        with phase("build"):
            model = Model.from_spec(spec, read)
        size(model)


class Counted:
    def __init__(self, con: Any, log: list[float]) -> None:
        self._con = con
        self._log = log

    def sql(self, *args: Any, **kwargs: Any) -> Any:
        self._log.append(0.0)
        return self._con.sql(*args, **kwargs)

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        self._log.append(0.0)
        return self._con.execute(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._con, name)


def repetition(table: Any) -> int:
    import duckdb

    dims = [c for c in table.column_names if c not in ("snapshot", "scenario")]
    if len(dims) == len(table.column_names) or not dims:
        return min(table.num_rows, 1) if not dims else table.num_rows
    con = duckdb.connect()
    con.register("t", table)
    ((distinct,),) = con.sql(
        f"SELECT count(*) FROM (SELECT DISTINCT {', '.join(dims)} FROM t)"
    ).fetchall()
    return int(distinct)


def profile(n: Any) -> None:
    import types

    import duckdb
    import pypsa.optimization.flat.record as module
    from datarecord.tools.mathspec import (
        BREAKPOINT,
        _entries,
        _labels,
        _positions,
        _table,
    )
    from pypsa.optimization.flat import contract, open_network, sources

    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        record = open_network(n, str(Path(tmp) / "record"))
        spec = contract(record.schema)
        for stage in PREPARE:
            getattr(module, stage)(record)
        program = spec.program
        start = time.perf_counter()
        flags = record.flags()
        entries = _entries(
            record.schema,
            {*program.relations, *program.parameters} - set(program.dimensions),
        )
        emit({"query": "flags+entries", "s": time.perf_counter() - start, "rows": 0})
        jobs: list[tuple[str, Callable[[], Any]]] = [
            (d, lambda d=d: _labels(record, d))
            for d in program.dimensions
            if d in record.schema.dimensions
        ]
        if BREAKPOINT in program.dimensions:
            jobs.append((BREAKPOINT, lambda: _positions(record, entries, program)))
        jobs += [
            (name, lambda name=name: _table(record, name, entries[name], flags))
            for name in (*program.relations, *program.parameters)
            if name in entries
        ]
        for name, job in jobs:
            start = time.perf_counter()
            table = job().to_arrow_table()
            emit(
                {
                    "query": name,
                    "s": time.perf_counter() - start,
                    "rows": table.num_rows,
                    "bytes": table.nbytes,
                    "distinct": repetition(table),
                }
            )
        start = time.perf_counter()
        con = record.con
        for _ in range(20):
            con.sql("SELECT 1").fetchall()
        emit({"query": "select1", "s": (time.perf_counter() - start) / 20, "rows": 1})
        log: list[float] = []
        real = duckdb.connect
        module.duckdb = types.SimpleNamespace(
            **{k: getattr(duckdb, k) for k in dir(duckdb) if not k.startswith("__")}
        )
        module.duckdb.connect = lambda *a, **k: Counted(real(*a, **k), log)
        split: dict[str, float] = {}
        try:
            with timed(split):
                start = time.perf_counter()
                sources(record, spec)
                total = time.perf_counter() - start
        finally:
            module.duckdb = duckdb
        emit({"sources": total, "split": split, "derived_queries": len(log)})


def check(nodes: int, snapshots: int, seed: int) -> None:
    from linopy import Model
    from proxy import proxy
    from pypsa.optimization.flat import contract, open_network, sources

    n = proxy(nodes, snapshots, seed)
    v2_model = n.optimize.create_model(include_objective_constant=False)
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        record = open_network(n, str(Path(tmp) / "record"))
        spec = contract(record.schema)
        model = Model.from_spec(spec, sources(record, spec))
    options = {"output_flag": False, "solver": "ipm"}
    model.solve("highs", **options)
    n.optimize(
        solver_name="highs", solver_options=options, include_objective_constant=False
    )
    gap = abs(model.objective.value - n.objective) / abs(n.objective)
    emit(
        {
            "check": "objective",
            "v2": float(n.objective),
            "flat": float(model.objective.value),
            "rel_gap": gap,
        }
    )
    for label, m in (("v2", v2_model), ("flat", model)):
        emit(
            {
                "check": label,
                "variables": {k: int(m.variables[k].labels.size) for k in m.variables},
                "constraints": {
                    k: int(m.constraints[k].labels.size) for k in m.constraints
                },
            }
        )
    if gap > 1e-6:
        sys.exit(f"objective gap {gap:.3g} above 1e-6")


ROUTES: dict[str, Callable[[Any], None]] = {"v2": v2, "flat": flat, "profile": profile}


def child(route: str, nodes: int, snapshots: int, seed: int) -> None:
    warnings.simplefilter("ignore")
    sys.path.insert(0, str(HERE))
    from proxy import proxy

    with phase("construct"):
        n = proxy(nodes, snapshots, seed)
    ROUTES[route](n)


def commits() -> dict[str, str]:
    out = {}
    for name in REPOS:
        path = WORKSPACE / "repos" / name
        head = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        dirty = subprocess.run(
            ["git", "-C", str(path), "status", "--porcelain", "--untracked-files=no"],
            capture_output=True,
            text=True,
            check=True,
        )
        out[name] = head.stdout.strip() + ("-dirty" if dirty.stdout.strip() else "")
    return out


def watch(
    cmd: list[str], cap_gib: float, floor_gib: float, timeout_s: float
) -> tuple[str, float, list[str], str]:
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    deadline = time.monotonic() + timeout_s
    status_path = f"/proc/{proc.pid}/status"
    last = 0.0
    reason = ""
    while proc.poll() is None:
        try:
            last = max(last, proc_kib(status_path, "VmRSS") * 1024 / MIB)
        except (FileNotFoundError, ProcessLookupError, RuntimeError):
            pass
        available = proc_kib("/proc/meminfo", "MemAvailable") * 1024 / GIB
        if last > cap_gib * 1024:
            reason = f"RSS passed {cap_gib} GiB"
        elif available < floor_gib:
            reason = f"MemAvailable fell below {floor_gib} GiB"
        if not reason and time.monotonic() > deadline:
            proc.send_signal(signal.SIGKILL)
            proc.communicate()
            return "timeout", last, [], f"ran longer than {timeout_s:.0f} s"
        if reason:
            proc.send_signal(signal.SIGKILL)
            break
        time.sleep(POLL_S)
    stdout, stderr = proc.communicate()
    if reason:
        return "oom", last, stdout.splitlines(), reason
    if proc.returncode != 0:
        lines = [line for line in stderr.splitlines() if line.strip()]
        error = next(
            (line for line in reversed(lines) if not line.startswith(" ")),
            f"exit {proc.returncode}",
        )
        return "error", last, stdout.splitlines(), error
    return "ok", last, stdout.splitlines(), ""


def measure(args: argparse.Namespace) -> None:
    pins = commits()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    for repeat in range(args.repeat):
        cmd = [
            sys.executable,
            __file__,
            "--child",
            "--route",
            args.route,
            "--nodes",
            str(args.nodes),
            "--snapshots",
            str(args.snapshots),
            "--seed",
            str(args.seed),
        ]
        status, last, lines, message = watch(
            cmd, args.cap_gib, args.floor_gib, args.timeout_s
        )
        row: dict[str, Any] = {
            "route": args.route,
            "nodes": args.nodes,
            "snapshots": args.snapshots,
            "repeat": repeat,
            "status": status,
            "max_rss_mib": last,
            "phases": {},
        }
        for line in lines:
            item = json.loads(line)
            if "phase" in item:
                row["phases"][item.pop("phase")] = item
            elif "query" in item:
                row.setdefault("queries", []).append(item)
            else:
                row.update(item)
        if message:
            row["message"] = message
        row["commits"] = pins
        with open(args.out, "a") as log:
            log.write(json.dumps(row) + "\n")
        print(
            json.dumps(
                {
                    k: row.get(k)
                    for k in (
                        "route",
                        "nodes",
                        "snapshots",
                        "repeat",
                        "status",
                        "variables",
                        "constraints",
                        "max_rss_mib",
                        "message",
                    )
                }
            ),
            flush=True,
        )
        if status != "ok":
            break


def spread(values: list[float], digits: int) -> str:
    mid = statistics.median(values)
    text = f"{mid:.{digits}f}"
    if mid and (max(values) - min(values)) / mid > 0.05:
        text += f" ({min(values):.{digits}f}–{max(values):.{digits}f})"
    return text


def totals(row: dict[str, Any]) -> dict[str, float]:
    built = {k: v for k, v in row["phases"].items() if k != "construct"}
    out = {
        "peak": max(v["peak_mib"] for v in built.values()) / 1024,
        "held": list(built.values())[-1]["held_mib"] / 1024,
        "s": sum(v["s"] for v in built.values()),
    }
    out |= {f"{k} s": v["s"] for k, v in built.items()}
    out |= {f"{k}() s": v for k, v in row.get("split", {}).items()}
    return out


def summary(path: str) -> None:
    rows = [
        json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()
    ]
    rows = [r for r in rows if r["route"] in ("v2", "flat")]
    keys = sorted(
        {(r["nodes"], r["snapshots"], r["route"]) for r in rows},
        key=lambda k: (k[0] * k[1], k[2] != "v2"),
    )
    columns = [
        "peak",
        "held",
        "s",
        "write_record s",
        "tables s",
        "prepare() s",
        "tables() s",
        "derived() s",
        "build s",
    ]
    print(
        "| route | nodes × T | runs | status | "
        + " | ".join(columns)
        + " | vars | cons | nnz |"
    )
    print("|---|---|---:|---|" + "---:|" * (len(columns) + 3))
    for nodes, snapshots, route in keys:
        group = [
            r
            for r in rows
            if (r["route"], r["nodes"], r["snapshots"]) == (route, nodes, snapshots)
        ]
        ok = [totals(r) for r in group if r["status"] == "ok"]
        head = f"| {route} | {nodes} × {snapshots} | {len(group)}"
        if not ok:
            bad = group[-1]
            print(
                f"{head} | {bad['status']} at {bad['max_rss_mib'] / 1024:.1f} GiB: {bad.get('message', '')} |"
            )
            continue
        cells = [
            spread([t[c] for t in ok], 2 if c in ("peak", "held") else 1)
            if c in ok[0]
            else ""
            for c in columns
        ]
        first = next(r for r in group if r["status"] == "ok")
        print(
            f"{head} | ok | "
            + " | ".join(cells)
            + f" | {first['variables']} | {first['constraints']} | {first.get('nonzeros', '')} |"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--route", choices=list(ROUTES))
    parser.add_argument("--nodes", type=int)
    parser.add_argument("--snapshots", type=int, default=8760)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--out", default=str(HERE / "results" / "measure.jsonl"))
    parser.add_argument("--cap-gib", type=float, default=11.0)
    parser.add_argument("--floor-gib", type=float, default=1.0)
    parser.add_argument("--timeout-s", type=float, default=1800.0)
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.check:
        warnings.simplefilter("ignore")
        sys.path.insert(0, str(HERE))
        check(args.nodes, args.snapshots, args.seed)
        return
    if args.summary:
        summary(args.out)
        return
    if args.route is None or args.nodes is None:
        parser.error("--route and --nodes are required")
    if args.child:
        try:
            child(args.route, args.nodes, args.snapshots, args.seed)
        except Exception as exc:
            traceback.print_exc()
            sys.exit(
                f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"
            )
        return
    measure(args)


if __name__ == "__main__":
    main()
