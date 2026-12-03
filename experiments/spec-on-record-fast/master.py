"""How fast is the classic build on PyPSA and linopy `master`? A reference for build A.

    MASTERS/.venv/bin/python experiments/spec-on-record-fast/master.py sweep [--runs 3] [--work DIR]
    MASTERS/.venv/bin/python experiments/spec-on-record-fast/master.py report

Run it with the python of a venv that has both masters installed. Paths,
both `create_model(consistency_check=False)`, no solve:

- M-mem: the synthetic network in memory, classic build.
- M-nc: `pypsa.Network(netcdf)` written beforehand, classic build.

Each run is a fresh process; the child and its measures are the old
harness's (`experiments/spec-on-record/sweep.py`).
"""

from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
OLD_DIR = HERE.parent / "spec-on-record"
OUT = HERE / "master.json"
WORKSPACE_PYTHON = HERE.parents[1] / ".venv" / "bin" / "python"
PATHS = ("M-mem", "M-nc")
SIZES = [(10, 168), (50, 730), (100, 1460), (300, 2190), (300, 4380)]
TIMEOUT = 3600

_spec = importlib.util.spec_from_file_location("old_sweep", OLD_DIR / "sweep.py")
old = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(old)


def imports() -> None:
    sys.path.insert(0, str(OLD_DIR))
    import linopy  # noqa: F401
    import pypsa  # noqa: F401
    import synthetic  # noqa: F401


def load(path: str, buses: int, snapshots: int, nc: Path) -> tuple[Any, float]:
    import pypsa
    from synthetic import network

    if path != "M-nc":
        return network(buses, snapshots, "series"), 0.0
    t0 = time.perf_counter()
    n = pypsa.Network(nc)
    return n, time.perf_counter() - t0


def child(path: str, buses: int, snapshots: int, nc: Path) -> dict[str, Any]:
    old.quiet()
    t0 = time.perf_counter()
    imports()
    t1 = time.perf_counter()
    rss_import = old.rss_mb()
    n, open_s = load(path, buses, snapshots, nc)
    t2 = time.perf_counter()
    rss_load = old.rss_mb()
    n.optimize.create_model(consistency_check=False)
    t3 = time.perf_counter()
    peak = old.peak_mb()
    return {
        "import_s": t1 - t0,
        "open_s": open_s,
        "load_s": t2 - t1 - open_s,
        "build_s": t3 - t2,
        "total_s": t3 - t1,
        "rss_import_mb": rss_import,
        "rss_load_mb": rss_load,
        "peak_mb": peak,
        "mb": peak - rss_import,
        "nvars": int(n.model.nvars),
        "ncons": int(n.model.ncons),
    }


def export(buses: int, snapshots: int, nc: Path) -> dict[str, Any]:
    old.quiet()
    imports()
    from synthetic import network

    t0 = time.perf_counter()
    network(buses, snapshots, "series").export_to_netcdf(nc)
    return {"export_s": time.perf_counter() - t0, "nc_mb": nc.stat().st_size / 2**20}


def spawn(args: list[str]) -> dict[str, Any]:
    cmd = [sys.executable, __file__, *args]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=TIMEOUT, check=False
        )
    except subprocess.TimeoutExpired:
        return {"error": f"timeout after {TIMEOUT} s"}
    if proc.returncode != 0:
        return {"error": f"exit {proc.returncode}", "stderr": proc.stderr[-3000:]}
    return json.loads(proc.stdout.strip().splitlines()[-1])


def env(python: Path) -> dict[str, Any]:
    code = (
        "import json, sys, importlib.metadata as md, subprocess, pathlib;"
        "import pypsa, linopy;"
        "head = lambda m: subprocess.run(['git', '-C', str(pathlib.Path(m.__file__).parents[1]),"
        " 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip();"
        "pk = ('pandas', 'numpy', 'xarray', 'polars', 'scipy', 'pypsa', 'linopy');"
        "print(json.dumps({'python': sys.version.split()[0], 'pypsa_commit': head(pypsa),"
        " 'linopy_commit': head(linopy), **{p: md.version(p) for p in pk}}))"
    )
    out = subprocess.run(
        [str(python), "-c", code], capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout.strip().splitlines()[-1])


def sweep(runs: int, work: Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {
        "timestamp": datetime.datetime.now(datetime.UTC).isoformat(),
        "env": {
            "master": env(Path(sys.executable)),
            "workspace": env(WORKSPACE_PYTHON),
        },
        "points": [],
    }
    for buses, snapshots in SIZES:
        nc = work / f"series-{buses}x{snapshots}.nc"
        point: dict[str, Any] = {"buses": buses, "snapshots": snapshots}
        point["export"] = spawn(["_export", str(buses), str(snapshots), str(nc)])
        point["runs"] = {p: [] for p in PATHS}
        for i in range(runs):
            for p in PATHS:
                args = ["_child", p, str(buses), str(snapshots), str(nc)]
                r = spawn(args)
                point["runs"][p].append(r)
                msg = r.get("error") or f"total {r['total_s']:.2f}s {r['mb']:.0f}MB"
                print(f"{buses}x{snapshots} {p} run{i}: {msg}", flush=True)
        nc.unlink(missing_ok=True)
        result["points"].append(point)
        OUT.write_text(json.dumps(result, indent=1) + "\n")
    shutil.rmtree(work, ignore_errors=True)


def spread(runs: list[dict[str, Any]], key: str) -> str:
    ok = [r[key] for r in runs if "error" not in r]
    return f"{min(ok):.2f}-{max(ok):.2f}" if ok else "fail"


def report() -> None:
    data = json.loads(OUT.read_text())
    print(
        "| buses × snapshots | path | variables | constraints | total s (min) | build s (min) | open s (min) | MB (min) | total s range |"
    )
    print("|" + " --- |" * 9)
    for d in data["points"]:
        for p in PATHS:
            runs = d["runs"][p]
            ok = [r for r in runs if "error" not in r]
            cells = [
                f"{d['buses']} × {d['snapshots']}",
                p,
                str(ok[0]["nvars"]) if ok else "-",
                str(ok[0]["ncons"]) if ok else "-",
                *(
                    old.cell(old.best(runs, k), ".2f")
                    for k in ("total_s", "build_s", "open_s")
                ),
                old.cell(old.best(runs, "mb"), ".0f"),
                spread(runs, "total_s"),
            ]
            print("| " + " | ".join(cells) + " |")


def main() -> None:
    cmd = sys.argv[1]
    if cmd == "_child":
        p, b, s, nc = sys.argv[2:]
        print(json.dumps(child(p, int(b), int(s), Path(nc))))
        return
    if cmd == "_export":
        b, s, nc = sys.argv[2:]
        print(json.dumps(export(int(b), int(s), Path(nc))))
        return
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sw = sub.add_parser("sweep")
    sw.add_argument("--runs", type=int, default=3)
    sw.add_argument("--work", type=Path, default=Path("/tmp/spec-on-record-master"))
    sub.add_parser("report")
    args = parser.parse_args()
    if args.cmd == "sweep":
        sweep(args.runs, args.work)
    else:
        report()


if __name__ == "__main__":
    main()
