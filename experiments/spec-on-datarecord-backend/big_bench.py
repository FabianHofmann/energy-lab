"""Build-only benchmark of the spec build on one large synthetic network, each build in a fresh process."""

import hashlib
import json
import os
import subprocess
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO = Path(os.environ.get("BENCH_REPO", HERE.parents[1] / "repos" / "PyPSA"))
REPEAT = int(os.environ.get("BENCH_REPEAT", "1"))
TAG = os.environ.get("BENCH_TAG", "")
OUT = Path(os.environ.get("BENCH_OUT", HERE / "out"))
sys.path.insert(0, str(REPO / "test"))
warnings.filterwarnings("ignore")

BUSES, SNAPSHOTS = int(sys.argv[2]) if len(sys.argv) > 2 else 300, int(sys.argv[3]) if len(sys.argv) > 3 else 2190
RECORD = OUT / f"big_{BUSES}_{SNAPSHOTS}" / "store"


def network():
    import pypsa

    rng = np.random.default_rng(0)
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=SNAPSHOTS, freq="h", name="snapshot"))
    buses = [f"b{i}" for i in range(BUSES)]
    n.add("Carrier", ["AC", "wind", "gas"], co2_emissions=[0, 0, 0.2])
    n.add("Bus", buses, carrier="AC", x=rng.uniform(0, 10, BUSES), y=rng.uniform(0, 10, BUSES))
    pairs = [(i, (i + 1) % BUSES) for i in range(BUSES)] + [(i, (i + 7) % BUSES) for i in range(0, BUSES, 3)]
    n.add(
        "Line",
        [f"l{i}" for i in range(len(pairs))],
        bus0=[buses[a] for a, _ in pairs],
        bus1=[buses[b] for _, b in pairs],
        x=0.1,
        r=0.01,
        s_nom=500,
        s_nom_extendable=True,
        capital_cost=10,
        carrier="AC",
    )
    daily = 1 + 0.3 * np.sin(np.arange(SNAPSHOTS) * 2 * np.pi / 24)
    load = 100 * daily[:, None] * rng.uniform(0.5, 1.5, BUSES)[None, :]
    n.add("Load", [f"d{i}" for i in range(BUSES)], bus=buses, p_set=pd.DataFrame(load, index=n.snapshots, columns=[f"d{i}" for i in range(BUSES)]))
    wind = rng.uniform(0, 1, (SNAPSHOTS, BUSES))
    n.add(
        "Generator",
        [f"w{i}" for i in range(BUSES)],
        bus=buses,
        carrier="wind",
        p_nom_extendable=True,
        capital_cost=100,
        p_max_pu=pd.DataFrame(wind, index=n.snapshots, columns=[f"w{i}" for i in range(BUSES)]),
    )
    cost = 50 + 10 * rng.uniform(0, 1, (SNAPSHOTS, BUSES))
    n.add(
        "Generator",
        [f"g{i}" for i in range(BUSES)],
        bus=buses,
        carrier="gas",
        p_nom=300,
        marginal_cost=pd.DataFrame(cost, index=n.snapshots, columns=[f"g{i}" for i in range(BUSES)]),
    )
    n.add("Generator", [f"s{i}" for i in range(BUSES)], bus=buses, carrier="gas", p_nom=50, marginal_cost=500)
    return n


def proc(key):
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(key + ":"):
            return int(line.split()[1])
    raise KeyError(key)


def child(path, build, check):
    from test_spec_record_direct import BUILDS, READS, entries, spec_build

    import pypsa

    n = network() if path == "memory" else pypsa.Network(RECORD)
    Path("/proc/self/clear_refs").write_text("5")
    before = proc("VmRSS")
    t0 = time.perf_counter()
    m = (spec_build if path == "memory" else BUILDS[build])(n, consistency_check=check == "check")
    build_s = time.perf_counter() - t0
    peak = proc("VmHWM")
    digest = hashlib.sha1(json.dumps(sorted((k, list(s), c) for k, (s, c) in entries(m).items())).encode()).hexdigest()
    from pypsa.components.components import _UNREAD

    dyn = {c.name: sorted(dict.keys(c._dynamic)) for c in n.components if c._dynamic is not _UNREAD}
    out = {
        "build_s": build_s,
        "peak_rss_mb": (peak - before) / 1024,
        "rss_before_mb": before / 1024,
        "entries": digest,
        "dynamic_loaded": sum(len(v) for v in dyn.values()),
        "dynamic_keys": dyn,
    }
    if READS:
        out["relations"] = len(READS[-1].relations)
    return out


def main():
    import pypsa

    if not RECORD.exists():
        t0 = time.perf_counter()
        n = network()
        RECORD.parent.mkdir(parents=True, exist_ok=True)
        n.export_to_datarecord(RECORD)
        print(f"wrote record in {time.perf_counter() - t0:.1f}s", file=sys.stderr)
    runs = [("memory", "spec"), ("lazy", "spec"), ("lazy", "direct")]
    results = {}
    for check in ("nocheck", "check"):
        for path, build in runs:
            key = f"{path}:{build}:{check}"
            tries = []
            for _ in range(REPEAT):
                p = subprocess.run(
                    [sys.executable, __file__, "child", str(BUSES), str(SNAPSHOTS), path, build, check],
                    capture_output=True, text=True, cwd=REPO,
                )
                if p.returncode:
                    tries = [{"error": p.stderr.strip().splitlines()[-1]}]
                    break
                tries.append(json.loads(p.stdout.strip().splitlines()[-1]))
            results[key] = min(tries, key=lambda r: r.get("build_s", 0))
            results[key]["build_s_all"] = [r.get("build_s") for r in tries]
            print(key, {k: v for k, v in results[key].items() if k != "dynamic_keys"}, file=sys.stderr, flush=True)
    (OUT / f"big_{BUSES}_{SNAPSHOTS}{TAG}.json").write_text(json.dumps(results, indent=1))
    ref = {c: results[f"memory:spec:{c}"].get("entries") for c in ("nocheck", "check")}
    print("| build | check | equal | relations | dynamic keys loaded | build s | peak RSS MB |")
    print("|---|---|---|---|---|---|---|")
    for key, r in results.items():
        path, build, check = key.split(":")
        if "error" in r:
            print(f"| {path} {build} | {check} | error: {r['error']} |")
            continue
        print(f"| {path} {build} | {check} | {'y' if r['entries'] == ref[check] else 'n'} | {r.get('relations', '')} | {r['dynamic_loaded'] if path != 'memory' else 'all'} | {r['build_s']:.2f} | {r['peak_rss_mb']:.0f} |")


if __name__ == "__main__":
    if sys.argv[1] == "child":
        print(json.dumps(child(*sys.argv[4:7])))
    else:
        main()
