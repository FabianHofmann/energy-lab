"""
Time and memory of building the model of a proxy network, by route.

Route ``v2`` builds with ``n.optimize.create_model()``; route ``flat`` writes
the network as a datarecord, reads its Arrow tables and builds with
``Model.from_spec``. Each repeat runs in a fresh child process, watched by the
parent, which kills it when its RSS passes ``--cap-gib`` or the machine's
available memory drops below ``--floor-gib`` and records ``status: "oom"``.

Per phase: wall seconds, ``VmRSS`` before, peak RSS (``VmHWM`` after a reset
through ``/proc/self/clear_refs``) and held RSS (``VmRSS`` after
``gc.collect()``).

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
    emit({"phase": name, "s": seconds, "before_mib": before, "peak_mib": peak, "held_mib": rss("VmRSS")})


def size(model: Any) -> None:
    emit({"variables": int(model.nvars), "constraints": int(model.ncons)})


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
        with phase("tables"):
            spec = contract(record.schema)
            read = sources(record, spec)
        with phase("build"):
            model = Model.from_spec(spec, read)
        size(model)


ROUTES: dict[str, Callable[[Any], None]] = {"v2": v2, "flat": flat}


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
        head = subprocess.run(["git", "-C", str(path), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True)
        dirty = subprocess.run(["git", "-C", str(path), "status", "--porcelain", "--untracked-files=no"], capture_output=True, text=True, check=True)
        out[name] = head.stdout.strip() + ("-dirty" if dirty.stdout.strip() else "")
    return out


def watch(cmd: list[str], cap_gib: float, floor_gib: float) -> tuple[str, float, list[str], str]:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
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
        if reason:
            proc.send_signal(signal.SIGKILL)
            break
        time.sleep(POLL_S)
    stdout, stderr = proc.communicate()
    if reason:
        return "oom", last, stdout.splitlines(), reason
    if proc.returncode != 0:
        lines = [line for line in stderr.splitlines() if line.strip()]
        error = next((line for line in reversed(lines) if not line.startswith(" ")), f"exit {proc.returncode}")
        return "error", last, stdout.splitlines(), error
    return "ok", last, stdout.splitlines(), ""


def measure(args: argparse.Namespace) -> None:
    pins = commits()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    for repeat in range(args.repeat):
        cmd = [sys.executable, __file__, "--child", "--route", args.route, "--nodes", str(args.nodes), "--snapshots", str(args.snapshots), "--seed", str(args.seed)]
        status, last, lines, message = watch(cmd, args.cap_gib, args.floor_gib)
        row: dict[str, Any] = {"route": args.route, "nodes": args.nodes, "snapshots": args.snapshots, "repeat": repeat, "status": status, "max_rss_mib": last, "phases": {}}
        for line in lines:
            item = json.loads(line)
            if "phase" in item:
                row["phases"][item.pop("phase")] = item
            else:
                row.update(item)
        if message:
            row["message"] = message
        row["commits"] = pins
        with open(args.out, "a") as log:
            log.write(json.dumps(row) + "\n")
        print(json.dumps({k: row.get(k) for k in ("route", "nodes", "snapshots", "repeat", "status", "variables", "constraints", "max_rss_mib", "message")}), flush=True)
        if status != "ok":
            break


def summary(path: str) -> None:
    rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    keys = sorted({(r["route"], r["nodes"], r["snapshots"]) for r in rows})
    print("| route | nodes | snapshots | runs | status | variables | constraints | phase | s | peak MiB | held MiB | peak Δ MiB |")
    print("|---|---:|---:|---:|---|---:|---:|---|---:|---:|---:|---:|")
    for key in keys:
        group = [r for r in rows if (r["route"], r["nodes"], r["snapshots"]) == key]
        ok = [r for r in group if r["status"] == "ok"]
        head = f"| {key[0]} | {key[1]} | {key[2]} | {len(group)}"
        if not ok:
            bad = group[-1]
            print(f"{head} | {bad['status']} (max RSS {bad['max_rss_mib']:.0f} MiB): {bad.get('message', '')} |")
            continue
        for name in ok[0]["phases"]:
            med = lambda k: statistics.median(r["phases"][name][k] for r in ok)
            delta = statistics.median(r["phases"][name]["peak_mib"] - r["phases"][name]["before_mib"] for r in ok)
            print(f"{head} | ok | {ok[0]['variables']} | {ok[0]['constraints']} | {name} | {med('s'):.2f} | {med('peak_mib'):.0f} | {med('held_mib'):.0f} | {delta:.0f} |")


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
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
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
            sys.exit(f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}")
        return
    measure(args)


if __name__ == "__main__":
    main()
