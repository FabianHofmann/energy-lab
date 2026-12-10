import resource
import sys
import time

import numpy as np
import pandas as pd
import pypsa
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import minimum_spanning_tree
from scipy.spatial import Delaunay

from networks import example

HOURS = 8760
TOTAL_LOAD = 350_000.0
LINES_PER_NODE = 1.5
HVDC_PER_NODE = 0.3
CO2_SHARE = 0.3
GENERATORS: dict[str, dict] = {
    "onwind": {"p_nom_extendable": True, "capital_cost": 101_644.0, "marginal_cost": 0.01},
    "offwind": {"p_nom_extendable": True, "capital_cost": 180_000.0, "marginal_cost": 0.02},
    "solar": {"p_nom_extendable": True, "capital_cost": 51_347.0, "marginal_cost": 0.005},
    "ror": {"marginal_cost": 0.0},
    "OCGT": {
        "p_nom_extendable": True,
        "capital_cost": 47_000.0,
        "marginal_cost": 70.0,
        "efficiency": 0.39,
    },
    "CCGT": {"marginal_cost": 45.0, "efficiency": 0.58},
    "coal": {"marginal_cost": 30.0, "efficiency": 0.4},
}
EMISSIONS: dict[str, float] = {"OCGT": 0.2, "CCGT": 0.2, "coal": 0.34}
FIXED_SHARE: dict[str, float] = {"ror": 0.05, "CCGT": 0.3, "coal": 0.2}


def hourly_profiles() -> pd.DataFrame:
    n = example("model-energy")
    base = pd.concat(
        [n.c.generators.dynamic.p_max_pu[["wind", "solar"]], n.c.loads.dynamic.p_set["demand"]],
        axis=1,
    )
    coarse = np.arange(len(base)) * 3.0
    fine = np.arange(HOURS, dtype=float)
    return pd.DataFrame(
        {c: np.interp(fine, coarse, base[c].to_numpy(), period=HOURS) for c in base}
    )


def spread(base: np.ndarray, shifts: np.ndarray, scales: np.ndarray, snapshots: int) -> np.ndarray:
    rows = (np.arange(snapshots)[:, None] - shifts[None, :]) % HOURS
    return base[rows] * scales[None, :]


def topology(xy: np.ndarray, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    simplices = Delaunay(xy).simplices
    edges = np.unique(
        np.sort(
            np.vstack([simplices[:, [0, 1]], simplices[:, [1, 2]], simplices[:, [0, 2]]]), axis=1
        ),
        axis=0,
    )
    length = np.linalg.norm(xy[edges[:, 0]] - xy[edges[:, 1]], axis=1)
    nodes = len(xy)
    tree = minimum_spanning_tree(
        coo_matrix((length, (edges[:, 0], edges[:, 1])), shape=(nodes, nodes))
    ).tocoo()
    in_tree = {tuple(sorted(e)) for e in zip(tree.row, tree.col, strict=True)}
    mask = np.array([tuple(e) in in_tree for e in edges])
    rest = np.flatnonzero(~mask)[np.argsort(length[~mask])]
    extra = int(round(LINES_PER_NODE * nodes)) - mask.sum()
    if extra < 1 or len(rest) < extra + int(round(HVDC_PER_NODE * nodes)):
        raise ValueError(f"{nodes} nodes cannot hold the target line and HVDC counts")
    ac = np.concatenate([np.flatnonzero(mask), rest[:extra]])
    dc = rng.choice(rest[extra:], size=int(round(HVDC_PER_NODE * nodes)), replace=False)
    return edges[ac], edges[np.sort(dc)]


def proxy(nodes: int, snapshots: int = HOURS, seed: int = 0) -> pypsa.Network:
    if not 3 <= nodes or not 1 <= snapshots <= HOURS:
        raise ValueError(f"need nodes >= 3 and 1 <= snapshots <= {HOURS}")
    rng = np.random.default_rng([seed, nodes])
    profiles = hourly_profiles()
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2019-01-01", periods=snapshots, freq="h"))
    carriers = [*GENERATORS, "AC", "DC", "PHS", "hydro", "battery", "H2"]
    n.add("Carrier", carriers, co2_emissions=[EMISSIONS.get(c, 0.0) for c in carriers])

    xy = rng.uniform(0, [3000.0, 2500.0], size=(nodes, 2))
    buses = pd.Index([f"N{i}" for i in range(nodes)])
    n.add("Bus", buses, x=xy[:, 0], y=xy[:, 1], v_nom=380.0, carrier="AC")
    n.add("Bus", buses + " battery", x=xy[:, 0], y=xy[:, 1], carrier="battery")
    n.add("Bus", buses + " H2", x=xy[:, 0], y=xy[:, 1], carrier="H2")

    weight = rng.lognormal(0.0, 0.5, nodes)
    mean_load = TOTAL_LOAD * weight / weight.sum()
    demand = profiles["demand"].to_numpy()
    load = spread(demand / demand.mean(), rng.integers(-2, 3, nodes), mean_load, snapshots)
    n.add(
        "Load",
        buses,
        suffix=" load",
        bus=buses,
        p_set=pd.DataFrame(load, n.snapshots, buses + " load"),
    )
    peak = mean_load * demand.max() / demand.mean()

    wind = profiles["wind"].to_numpy()
    ror_base = pd.Series(wind).rolling(168, min_periods=1, center=True).mean().to_numpy()
    pu = {
        "onwind": spread(
            wind, rng.integers(-72, 73, nodes), rng.uniform(0.7, 1.3, nodes), snapshots
        ),
        "offwind": spread(
            wind, rng.integers(-72, 73, nodes), rng.uniform(1.1, 1.6, nodes), snapshots
        ),
        "solar": spread(
            profiles["solar"].to_numpy(),
            rng.integers(-2, 3, nodes),
            rng.uniform(0.7, 1.3, nodes),
            snapshots,
        ),
        "ror": spread(
            ror_base / ror_base.max(),
            rng.integers(-240, 241, nodes),
            rng.uniform(0.4, 0.9, nodes),
            snapshots,
        ),
    }
    for carrier, attrs in GENERATORS.items():
        names = buses + f" {carrier}"
        kwargs = dict(attrs)
        if carrier in pu:
            kwargs["p_max_pu"] = pd.DataFrame(np.clip(pu[carrier], 0.0, 1.0), n.snapshots, names)
        if carrier in FIXED_SHARE:
            kwargs["p_nom"] = FIXED_SHARE[carrier] * peak * rng.uniform(0.5, 1.5, nodes)
        n.add("Generator", names, bus=buses, carrier=carrier, **kwargs)

    hydro_nom = 0.05 * peak * rng.uniform(0.2, 1.8, nodes)
    inflow = pd.DataFrame(pu["ror"] * hydro_nom * 0.5, n.snapshots, buses + " hydro")
    n.add(
        "StorageUnit",
        buses + " PHS",
        bus=buses,
        carrier="PHS",
        p_nom=0.03 * peak,
        max_hours=6,
        efficiency_store=0.87,
        efficiency_dispatch=0.87,
        cyclic_state_of_charge=True,
    )
    n.add(
        "StorageUnit",
        buses + " hydro",
        bus=buses,
        carrier="hydro",
        p_nom=hydro_nom,
        max_hours=200,
        efficiency_store=0.0,
        efficiency_dispatch=0.9,
        inflow=inflow,
        cyclic_state_of_charge=True,
    )

    n.add(
        "Store",
        buses + " battery",
        bus=buses + " battery",
        carrier="battery",
        e_nom_extendable=True,
        e_cyclic=True,
        capital_cost=15_000.0,
    )
    n.add(
        "Store",
        buses + " H2",
        bus=buses + " H2",
        carrier="H2",
        e_nom_extendable=True,
        e_cyclic=True,
        capital_cost=148.3,
    )
    links = [
        ("battery charger", buses, buses + " battery", 0.96, 30_000.0),
        ("battery discharger", buses + " battery", buses, 0.96, 0.0),
        ("electrolysis", buses, buses + " H2", 0.62, 188_716.0),
        ("fuel cell", buses + " H2", buses, 0.41, 116_387.0),
    ]
    for name, bus0, bus1, efficiency, cost in links:
        n.add(
            "Link",
            buses + f" {name}",
            bus0=bus0,
            bus1=bus1,
            carrier=name.split()[0] if "battery" in name else "H2",
            efficiency=efficiency,
            p_nom_extendable=True,
            capital_cost=cost,
        )

    ac, dc = topology(xy, rng)
    for kind, edges in (("line", ac), ("hvdc", dc)):
        length = 1.25 * np.linalg.norm(xy[edges[:, 0]] - xy[edges[:, 1]], axis=1)
        names = [f"{kind} {a}-{b}" for a, b in edges]
        ends = {"bus0": buses[edges[:, 0]], "bus1": buses[edges[:, 1]]}
        capacity = np.round(rng.uniform(500.0, 3000.0, len(edges)), -1)
        if kind == "line":
            n.add(
                "Line",
                names,
                **ends,
                carrier="AC",
                length=length,
                x=0.25 * length,
                r=0.03 * length,
                s_nom=capacity,
                s_nom_min=capacity,
                s_nom_extendable=True,
                s_max_pu=0.7,
                capital_cost=40.0 * length,
            )
        else:
            n.add(
                "Link",
                names,
                **ends,
                carrier="DC",
                length=length,
                p_nom=capacity,
                p_nom_min=capacity,
                p_nom_extendable=True,
                p_min_pu=-1.0,
                efficiency=1.0,
                capital_cost=150.0 * length,
            )

    hours = n.snapshot_weightings.generators.sum()
    limit = CO2_SHARE * EMISSIONS["CCGT"] / GENERATORS["CCGT"]["efficiency"] * TOTAL_LOAD * hours
    n.add(
        "GlobalConstraint",
        "CO2Limit",
        type="primary_energy",
        carrier_attribute="co2_emissions",
        sense="<=",
        constant=limit,
    )
    return n


def counts(n: pypsa.Network) -> dict[str, int]:
    return {
        c.name: len(c.static)
        for c in n.components
        if len(c.static) and c.name not in ("Carrier", "LineType", "TransformerType")
    }


def main(nodes: list[int]) -> None:
    for size in nodes:
        start = time.perf_counter()
        n = proxy(size)
        seconds = time.perf_counter() - start
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        print(
            {
                "nodes": size,
                "snapshots": len(n.snapshots),
                "seconds": round(seconds, 2),
                "max_rss_mb": round(rss),
                **counts(n),
            },
            flush=True,
        )


if __name__ == "__main__":
    main([int(a) for a in sys.argv[1:]] or [37, 128, 512])
