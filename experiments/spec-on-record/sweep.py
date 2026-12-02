"""Does the record path save time or memory? Sweep size and density.

    uv run python experiments/spec-on-record/sweep.py check
    uv run python experiments/spec-on-record/sweep.py sweep [--runs 3] [--work DIR] [--paths C2]
    uv run python experiments/spec-on-record/sweep.py profile BUSES SNAPSHOTS [--out DIR] [--paths C2]
    uv run python experiments/spec-on-record/sweep.py handed BUSES SNAPSHOTS [--paths C C2]

`check` asserts the builds equal at 10 x 48 for every density. `sweep`
writes each record once, then times each path from the record, end to end,
in a fresh process and appends to `sweep.json`; a point already there gets
the paths it lacks. `profile` profiles the same end-to-end run. `handed`
counts the rows and MB linopy reads from the sources. Paths:

- A: the synthetic network generated in memory, `create_model`. Reference
  only: it does not start from a record.
- A': `PyPSA.build(record)` (open, then read every frame into pandas),
  `create_model`.
- B: `pypsa.Network(record)` (lazy), `create_model`.
- C: as B, inside `record.direct()`.
- C2: as B, inside `record.direct(expand=False)`.

Every build is spec formulation, `create_model(consistency_check=False)`, no solve.
"""

from __future__ import annotations

import argparse
import json
import logging
import resource
import shutil
import subprocess
import sys
import time
import warnings
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
OUT = HERE / "sweep.json"
PATHS = ("A'", "B", "C", "C2", "A")
SIZES = [(10, 168), (50, 730), (100, 1460), (300, 2190), (300, 4380)]
DENSITY_SIZE = (100, 1460)
TIMEOUT = 3600


def rss_mb() -> float:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    raise RuntimeError("no VmRSS in /proc/self/status")


def peak_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def quiet() -> None:
    warnings.simplefilter("ignore")
    logging.disable(logging.WARNING)


def imports() -> None:
    sys.path.insert(0, str(HERE))
    import datarecord  # noqa: F401
    import duckdb  # noqa: F401
    import linopy  # noqa: F401
    import pypsa
    import synthetic  # noqa: F401
    from pypsa.network.io.datarecord import PyPSA  # noqa: F401
    from pypsa.optimization.spec import record  # noqa: F401

    pypsa.options.params.optimize.formulation = "spec"


def eager(store: Path) -> tuple[Any, float]:
    """`PyPSA.build` on the store's one revision, and the seconds until its `open` returned."""
    from datarecord import Workspace
    from pypsa.network.io.datarecord import PyPSA

    t0 = time.perf_counter()
    opened: list[float] = []
    lazy_open = PyPSA.open

    def timed_open(record: Any) -> Any:
        n = lazy_open(record)
        opened.append(time.perf_counter() - t0)
        return n

    (revision,) = Workspace.process().store(str(store)).revisions()
    PyPSA.open = timed_open
    try:
        n = PyPSA.build(revision.record)
    finally:
        del PyPSA.open
    return n, opened[0]


def load(
    path: str, buses: int, snapshots: int, density: str, store: Path
) -> tuple[Any, float]:
    """The network and the seconds spent opening the record, 0 for A."""
    import pypsa
    from synthetic import network

    if path == "A":
        return network(buses, snapshots, density), 0.0
    if path == "A'":
        return eager(store)
    t0 = time.perf_counter()
    n = pypsa.Network(store)
    return n, time.perf_counter() - t0


def build(path: str, n) -> None:
    from pypsa.optimization.spec.record import direct

    if path in ("C", "C2"):
        with direct(expand=path == "C"):
            n.optimize.create_model(consistency_check=False)
    else:
        n.optimize.create_model(consistency_check=False)


def child(
    path: str, buses: int, snapshots: int, density: str, store: Path
) -> dict[str, Any]:
    quiet()
    t0 = time.perf_counter()
    imports()
    t1 = time.perf_counter()
    rss_import = rss_mb()
    n, open_s = load(path, buses, snapshots, density, store)
    t2 = time.perf_counter()
    rss_load = rss_mb()
    build(path, n)
    t3 = time.perf_counter()
    peak = peak_mb()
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


def export(buses: int, snapshots: int, density: str, store: Path) -> dict[str, Any]:
    quiet()
    imports()
    from synthetic import network

    t0 = time.perf_counter()
    n = network(buses, snapshots, density)
    t1 = time.perf_counter()
    n.export_to_datarecord(store)
    t2 = time.perf_counter()
    size = sum(f.stat().st_size for f in store.rglob("*") if f.is_file())
    return {"generate_s": t1 - t0, "export_s": t2 - t1, "record_mb": size / 2**20}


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


def point(
    res: dict[str, Any], paths: list[str], runs: int, work: Path
) -> dict[str, Any]:
    buses, snapshots, density = res["buses"], res["snapshots"], res["density"]
    store = work / f"{density}-{buses}x{snapshots}"
    shutil.rmtree(store, ignore_errors=True)
    export = spawn(["_export", str(buses), str(snapshots), density, str(store)])
    res.setdefault("export", export)
    res.setdefault("runs", {})
    res["runs"].update({p: [] for p in paths})
    for i in range(runs):
        for p in paths:
            if p != "A" and "error" in export:
                continue
            r = spawn(["_child", p, str(buses), str(snapshots), density, str(store)])
            res["runs"][p].append(r)
            msg = r.get("error") or f"total {r['total_s']:.1f}s {r['mb']:.0f}MB"
            print(f"{density} {buses}x{snapshots} {p} run{i}: {msg}", flush=True)
    shutil.rmtree(store, ignore_errors=True)
    return res


def sweep(runs: int, work: Path, paths: list[str]) -> None:
    work.mkdir(parents=True, exist_ok=True)
    done = json.loads(OUT.read_text()) if OUT.exists() else []
    have = {(d["buses"], d["snapshots"], d["density"]): d for d in done}
    points = [(b, s, "series") for b, s in SIZES]
    points += [(*DENSITY_SIZE, d) for d in ("broadcast", "sparse")]
    for b, s, d in points:
        res = have.get((b, s, d))
        if res is None:
            res = {"buses": b, "snapshots": s, "density": d}
            done.append(res)
        lacking = [p for p in paths if p not in res.get("runs", {})]
        if not lacking:
            continue
        point(res, lacking, runs, work)
        OUT.write_text(json.dumps(done, indent=1) + "\n")
        if any("error" in r for p in lacking for r in res["runs"][p]):
            print(f"{d} {b}x{s}: failure recorded", flush=True)


def check() -> None:
    import tempfile
    from collections import Counter

    quiet()
    imports()
    import pypsa
    from linopy.testing import assert_model_equal
    from pypsa.components.components import _UNREAD
    from pypsa.optimization.spec.record import direct
    from synthetic import DENSITIES, network

    tmp = Path(tempfile.mkdtemp())
    for density in DENSITIES:
        a = network(10, 48, density)
        a.export_to_datarecord(tmp / density)
        a.optimize.create_model(consistency_check=False)
        a_eager, _ = eager(tmp / density)
        unread = {
            c.name
            for c in a_eager.components
            for store in (c._static, c.dynamic, c.piecewise)
            if store is _UNREAD or getattr(store, "pending", None)
        }
        assert not unread, f"A' left unread: {unread}"
        a_eager.optimize.create_model(consistency_check=False)
        b = pypsa.Network(tmp / density)
        b.optimize.create_model(consistency_check=False)
        built = {"A'": a_eager.model, "B": b.model}
        for name in ("C", "C2"):
            c = pypsa.Network(tmp / density)
            with direct(expand=name == "C") as reads:
                c.optimize.create_model(consistency_check=False)
            built[name] = c.model
        for name, m in built.items():
            assert_model_equal(a.model, m)
            print(f"{density}: A == {name}")
        reasons = Counter(reads.pandas.values())
        print(f"{density}: {len(reads.direct)} keys direct, pandas {dict(reasons)}")
    shutil.rmtree(tmp)


def profile(buses: int, snapshots: int, out: Path, paths: list[str]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    store = out / f"series-{buses}x{snapshots}"
    shutil.rmtree(store, ignore_errors=True)
    print(spawn(["_export", str(buses), str(snapshots), "series", str(store)]))
    for p in paths:
        dump = out / f"profile-{p}-{buses}x{snapshots}.prof"
        print(
            p, spawn(["_profile", p, str(buses), str(snapshots), str(store), str(dump)])
        )
    shutil.rmtree(store)


def _profile(
    path: str, buses: int, snapshots: int, store: Path, dump: Path
) -> dict[str, Any]:
    import cProfile

    quiet()
    imports()

    def run() -> None:
        n, _ = load(path, buses, snapshots, "series", store)
        build(path, n)

    prof = cProfile.Profile()
    t0 = time.perf_counter()
    prof.runcall(run)
    prof.dump_stats(dump)
    return {"profiled_total_s": time.perf_counter() - t0, "dump": str(dump)}


def handed(buses: int, snapshots: int, paths: list[str]) -> None:
    """Print, per path, the frames, rows and MB linopy reads from the sources at one size."""
    import tempfile

    store = Path(tempfile.mkdtemp()) / "store"
    print(spawn(["_export", str(buses), str(snapshots), "series", str(store)]))
    for p in paths:
        print(p, spawn(["_handed", p, str(buses), str(snapshots), str(store)]))
    shutil.rmtree(store.parent)


def _handed(path: str, buses: int, snapshots: int, store: Path) -> dict[str, Any]:
    quiet()
    imports()
    from linopy.spec import attach

    frames: list[Any] = []
    as_frame = attach._as_frame

    def counted(obj: Any) -> Any:
        frame = as_frame(obj)
        frames.append(frame)
        return frame

    attach._as_frame = counted
    n, _ = load(path, buses, snapshots, "series", store)
    build(path, n)
    with_snapshot = [f for f in frames if "snapshot" in f.columns]
    return {
        "frames": len(frames),
        "rows": sum(len(f) for f in frames),
        "mb": sum(f.estimated_size() for f in frames) / 2**20,
        "frames_with_snapshot": len(with_snapshot),
        "rows_with_snapshot": sum(len(f) for f in with_snapshot),
        "largest": sorted(((len(f), f.columns[-1]) for f in frames), reverse=True)[:4],
    }


LAYERS = (
    ("repos/PyPSA/pypsa/network/io/datarecord/", "pypsa record backend"),
    ("repos/PyPSA/", "pypsa"),
    ("repos/datarecord/", "datarecord+duckdb"),
    ("duckdb", "datarecord+duckdb"),
    ("repos/linopy/", "linopy"),
    ("repos/mathspec/", "mathspec"),
    ("xarray", "xarray"),
    ("polars", "polars"),
    ("pandas", "pandas"),
    ("numpy", "numpy"),
)


def layer(file: str, name: str) -> str:
    where = f"{file} {name}"
    return next((lab for key, lab in LAYERS if key in where), "other")


def summarise(dump: Path, top: int) -> None:
    import pstats

    stats = pstats.Stats(str(dump)).stats
    total = max(ct for _, _, _, ct, _ in stats.values())
    own: dict[str, float] = {}
    rows = []
    for (file, line, name), (_, calls, tt, ct, _) in stats.items():
        lab = layer(file, name)
        own[lab] = own.get(lab, 0.0) + tt
        short = file.split("/repos/")[-1].split("site-packages/")[-1]
        rows.append((ct, tt, calls, lab, f"{short}:{line}({name})"))
    print(f"## {dump.name}: {total:.1f} s\n\nself time by layer:")
    for lab, tt in sorted(own.items(), key=lambda x: -x[1]):
        print(f"  {lab:20s} {tt:7.1f} s  {100 * tt / total:5.1f} %")
    print("\ntop cumulative:")
    for ct, tt, calls, lab, where in sorted(rows, reverse=True)[:top]:
        print(f"  {ct:7.1f} {tt:7.1f} {calls:8d}  {lab:18s} {where}")


def best(runs: list[dict[str, Any]], key: str) -> float | None:
    ok = [r[key] for r in runs if "error" not in r]
    return min(ok) if ok else None


def cell(x: float | None, fmt: str = ".1f") -> str:
    return "fail" if x is None else format(x, fmt)


def report() -> None:
    """Print the summary table, then one row per point and path; each cell is the minimum over runs."""
    points = json.loads(OUT.read_text())
    record_paths = [p for p in PATHS if p != "A"]
    print(
        "| buses × snapshots | density | variables | record MB | "
        + " | ".join(f"{p} total s" for p in PATHS)
        + " | "
        + " | ".join(f"{p} MB" for p in PATHS)
        + " |"
    )
    print("|" + " --- |" * (4 + 2 * len(PATHS)))
    for d in points:
        runs = d["runs"]
        ok = [r for rs in runs.values() for r in rs if "error" not in r]
        cells = [
            f"{d['buses']} × {d['snapshots']}",
            d["density"],
            f"{ok[0]['nvars'] / 1e6:.2f} M" if ok else "-",
            cell(d["export"].get("record_mb"), ".2f"),
            *(cell(best(runs.get(p, []), "total_s")) for p in PATHS),
            *(cell(best(runs.get(p, []), "mb"), ".0f") for p in PATHS),
        ]
        print("| " + " | ".join(cells) + " |")
    print()
    print(
        "| buses × snapshots | density | path | open s | load s | build s | total s | load MB | peak MB |"
    )
    print("|" + " --- |" * 9)
    for d in points:
        for p in [*record_paths, "A"]:
            runs = d["runs"].get(p, [])
            load_mb = [
                {"x": r["rss_load_mb"] - r["rss_import_mb"]}
                for r in runs
                if "error" not in r
            ]
            cells = [
                f"{d['buses']} × {d['snapshots']}",
                d["density"],
                p,
                *(
                    cell(best(runs, k))
                    for k in ("open_s", "load_s", "build_s", "total_s")
                ),
                cell(best(load_mb, "x"), ".0f"),
                cell(best(runs, "mb"), ".0f"),
            ]
            print("| " + " | ".join(cells) + " |")


def main() -> None:
    if sys.argv[1] == "_child":
        path, b, s, d, store = sys.argv[2:]
        print(json.dumps(child(path, int(b), int(s), d, Path(store))))
        return
    if sys.argv[1] == "_profile":
        p, b, s, store, dump = sys.argv[2:]
        print(json.dumps(_profile(p, int(b), int(s), Path(store), Path(dump))))
        return
    if sys.argv[1] == "_handed":
        p, b, s, store = sys.argv[2:]
        print(json.dumps(_handed(p, int(b), int(s), Path(store))))
        return
    if sys.argv[1] == "_export":
        b, s, d, store = sys.argv[2:]
        print(json.dumps(export(int(b), int(s), d, Path(store))))
        return
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sw = sub.add_parser("sweep")
    sw.add_argument("--runs", type=int, default=3)
    sw.add_argument("--work", type=Path, default=Path("/tmp/spec-on-record-sweep"))
    sw.add_argument("--paths", nargs="+", default=list(PATHS))
    pr = sub.add_parser("profile")
    pr.add_argument("buses", type=int)
    pr.add_argument("snapshots", type=int)
    pr.add_argument("--out", type=Path, default=Path("/tmp/spec-on-record-sweep"))
    pr.add_argument("--paths", nargs="+", default=["B", "C"])
    hd = sub.add_parser("handed")
    hd.add_argument("buses", type=int)
    hd.add_argument("snapshots", type=int)
    hd.add_argument("--paths", nargs="+", default=["C", "C2"])
    sub.add_parser("report")
    sm = sub.add_parser("summarise")
    sm.add_argument("dumps", type=Path, nargs="+")
    sm.add_argument("--top", type=int, default=25)
    args = parser.parse_args()
    if args.cmd == "check":
        check()
    elif args.cmd == "sweep":
        sweep(args.runs, args.work, args.paths)
    elif args.cmd == "profile":
        profile(args.buses, args.snapshots, args.out, args.paths)
    elif args.cmd == "handed":
        handed(args.buses, args.snapshots, args.paths)
    elif args.cmd == "report":
        report()
    else:
        for dump in args.dumps:
            summarise(dump, args.top)


if __name__ == "__main__":
    main()
