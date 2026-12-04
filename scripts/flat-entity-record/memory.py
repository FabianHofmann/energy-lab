"""
Memory of a variable that only some entities have, in a flat model (I2).

Form A declares it over the full ``[snapshot, entity]`` grid with a ``where:``
mask; form B over ``[snapshot, committable]``, a dimension ``over: [entity]``
that lists only the entities that have it. Each form adds ``x <= cap``; the
``+link`` forms also add ``power[snapshot, entity]`` for every entity and tie
it to the sparse variable. ``power`` alone is the baseline of the link forms.
``A'`` asks ``Model.from_spec`` for a dense store (``sparse=False``).

Each run is a fresh subprocess. Peak RSS is ``VmHWM`` after resetting it
through ``/proc/self/clear_refs`` just before the build (Linux only).

    uv run python scripts/flat-entity-record/memory.py sweep --out LOG.jsonl
"""

from __future__ import annotations

import argparse
import gc
import json
import statistics
import subprocess
import sys
import time
import tracemalloc
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa

HEAD = """
dimensions:
  snapshot: {dtype: int, ordered: true}
  entity: {}
  committable: {over: [entity]}
parameters:
  cap: {dims: [entity]}
  has_status: {dims: [entity], dtype: bool}
"""
POWER = "  power: {dims: [snapshot, entity], bounds: {lower: 0}}\n"
STATUS_A = "  status: {dims: [snapshot, entity], where: has_status, bounds: {lower: 0, upper: 1}}\n"
STATUS_B = "  status: {dims: [snapshot, committable], bounds: {lower: 0, upper: 1}}\n"
CAP_A = '  status_cap: {dims: [snapshot, entity], where: has_status, expression: "status <= cap"}\n'
CAP_B = '  status_cap: {dims: [snapshot, committable], expression: "status <= at(cap, by=committable[entity])"}\n'
LINK_A = '  link: {dims: [snapshot, entity], where: has_status, expression: "power <= cap * status"}\n'
LINK_B = (
    "  link: {dims: [snapshot, committable], expression: "
    '"at(power, by=committable[entity]) <= at(cap, by=committable[entity]) * status"}\n'
)
FORMS: dict[str, tuple[str, str, str]] = {
    "A": (STATUS_A, CAP_A, "sum(status)"),
    "A'": (STATUS_A, CAP_A, "sum(status)"),
    "B": (STATUS_B, CAP_B, "sum(status)"),
    "A+link": (STATUS_A + POWER, CAP_A + LINK_A, "sum(status) + sum(power)"),
    "B+link": (STATUS_B + POWER, CAP_B + LINK_B, "sum(status) + sum(power)"),
    "power": (POWER, "", "sum(power)"),
}
MIB = 2**20


def spec(form: str) -> str:
    variables, constraints, objective = FORMS[form]
    text = HEAD + "variables:\n" + variables
    if constraints:
        text += "constraints:\n" + constraints
    return text + f'objective: {{sense: minimize, expression: "{objective}"}}\n'


def sources(n: int, t: int, f: float) -> dict[str, Any]:
    entity = np.array([f"e{i:06d}" for i in range(n)])
    has = np.zeros(n, dtype=bool)
    has[:: round(1 / f)] = True
    return {
        "snapshot": np.arange(t),
        "entity": entity,
        "committable": pa.table({"entity": entity[has]}),
        "cap": pa.table({"entity": entity, "cap": np.linspace(1.0, 2.0, n)}),
        "has_status": pa.table({"entity": entity, "has_status": has}),
    }


def status(key: str) -> int:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(f"{key}:"):
            return int(line.split()[1]) * 1024
    raise RuntimeError(f"no {key} in /proc/self/status")


def build(form: str, data: dict[str, Any]) -> Any:
    from linopy import Model

    kwargs = {"sparse": False} if form == "A'" else {}
    return Model.from_spec(spec(form), data, **kwargs)


def held(model: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name in model.variables:
        labels = model.variables[name].labels.values
        out[f"var_{name}_grid"] = int(labels.size)
        out[f"var_{name}_cells"] = int((labels != -1).sum())
        out[f"var_{name}_mib"] = model.variables[name].data.nbytes / MIB
    for name in model.constraints:
        con = model.constraints[name]
        store = con._lhs._store
        out[f"con_{name}_grid"] = int(store.n_cells)
        out[f"con_{name}_rows"] = int((con.labels.values != -1).sum())
        out[f"con_{name}_nterm"] = int(store.nterm)
    return out


def run(n: int, t: int, f: float, form: str, mode: str) -> dict[str, Any]:
    warnings.simplefilter("ignore")
    try:
        build(form, sources(20, 4, 0.5))
    except Exception:
        pass
    data = sources(n, t, f)
    gc.collect()
    result: dict[str, Any] = {"n": n, "t": t, "f": f, "form": form, "mode": mode}
    Path("/proc/self/clear_refs").write_text("5")
    before = status("VmRSS")
    if mode == "trace":
        tracemalloc.start()
    start = time.perf_counter()
    try:
        model = build(form, data)
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {str(exc).splitlines()[0]}"
        return result
    result["build_s"] = time.perf_counter() - start
    if mode == "trace":
        result["trace_peak_mib"] = tracemalloc.get_traced_memory()[1] / MIB
        tracemalloc.stop()
    else:
        result["rss_peak_delta_mib"] = (status("VmHWM") - before) / MIB
        gc.collect()
        result["rss_held_delta_mib"] = (status("VmRSS") - before) / MIB
    result.update(held(model))
    return result


def sweep(args: argparse.Namespace) -> None:
    rows: list[dict[str, Any]] = []
    with open(args.out, "a") as log:
        for t in args.t:
            for n in args.n:
                for f in args.f:
                    for form in args.forms:
                        if form == "power" and f != args.f[0]:
                            continue
                        modes = ["rss"] * args.reps + ["trace"]
                        for mode in modes:
                            cmd = [sys.executable, __file__, "run", str(n), str(t), str(f), form, mode]
                            proc = subprocess.run(cmd, capture_output=True, text=True)
                            if proc.returncode == 0:
                                row = json.loads(proc.stdout.strip().splitlines()[-1])
                            else:
                                tail = (proc.stderr.strip().splitlines() or ["no stderr"])[-1]
                                row = {"n": n, "t": t, "f": f, "form": form, "mode": mode,
                                       "error": f"exit {proc.returncode}: {tail}"}
                            log.write(json.dumps(row) + "\n")
                            log.flush()
                            rows.append(row)
                            print(json.dumps({k: row.get(k) for k in ("n", "t", "f", "form", "mode", "build_s", "rss_peak_delta_mib", "trace_peak_mib", "error")}), flush=True)
                            if "error" in row:
                                break
    table(rows)


def table(rows: list[dict[str, Any]]) -> None:
    keys = sorted({(r["t"], r["n"], r["f"], r["form"]) for r in rows})
    print("| N | T | f | form | peak RSS Δ MiB | held RSS Δ MiB | tracemalloc peak MiB | build s | status cells | status grid | power cells | con rows | con grid cells |")
    print("|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for t, n, f, form in keys:
        group = [r for r in rows if (r["t"], r["n"], r["f"], r["form"]) == (t, n, f, form)]
        errors = [r["error"] for r in group if "error" in r]
        if errors:
            print(f"| {n} | {t} | {f:.0%} | {form} | {errors[0]} |")
            continue
        rss_runs = [r for r in group if r["mode"] == "rss"]
        trace = [r for r in group if r["mode"] == "trace"]
        med = lambda k: statistics.median(r[k] for r in rss_runs)
        first = rss_runs[0]
        rows_ = sum(v for k, v in first.items() if k.startswith("con_") and k.endswith("_rows"))
        grid = sum(v for k, v in first.items() if k.startswith("con_") and k.endswith("_grid"))
        print(
            f"| {n} | {t} | {f:.0%} | {form} | {med('rss_peak_delta_mib'):.1f} | {med('rss_held_delta_mib'):.1f} "
            f"| {trace[0]['trace_peak_mib'] if trace else float('nan'):.1f} | {med('build_s'):.2f} "
            f"| {first.get('var_status_cells', '-')} | {first.get('var_status_grid', '-')} | {first.get('var_power_cells', '-')} "
            f"| {rows_} | {grid} |"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    one = sub.add_parser("run")
    one.add_argument("n", type=int)
    one.add_argument("t", type=int)
    one.add_argument("f", type=float)
    one.add_argument("form", choices=list(FORMS))
    one.add_argument("mode", choices=["rss", "trace"])
    many = sub.add_parser("sweep")
    many.add_argument("--n", type=int, nargs="+", default=[1000, 5000, 10000])
    many.add_argument("--t", type=int, nargs="+", default=[8760])
    many.add_argument("--f", type=float, nargs="+", default=[0.01, 0.1])
    many.add_argument("--forms", nargs="+", default=list(FORMS), choices=list(FORMS))
    many.add_argument("--reps", type=int, default=3)
    many.add_argument("--out", required=True)
    rerun = sub.add_parser("table")
    rerun.add_argument("log")
    args = parser.parse_args()
    if args.cmd == "run":
        print(json.dumps(run(args.n, args.t, args.f, args.form, args.mode)))
    elif args.cmd == "sweep":
        sweep(args)
    else:
        table([json.loads(line) for line in Path(args.log).read_text().splitlines()])


if __name__ == "__main__":
    main()
