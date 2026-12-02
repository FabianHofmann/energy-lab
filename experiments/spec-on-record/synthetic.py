"""A scalable synthetic network for the record-path sweep.

    network(buses, snapshots, density) -> pypsa.Network

Per bus: a solar, a wind and a gas generator, a load and a storage unit.
Lines form a ring plus `buses // 2` random chords; `buses // 5` DC links join
random bus pairs. Snapshots are hourly from 2030-01-01. The seed is fixed, so
equal arguments give equal networks.

Densities (what goes into the record):

- `broadcast`: `p_max_pu`, `marginal_cost` and load `p_set` static, one value
  per component.
- `series`: the same attributes as hourly series: `p_max_pu` for solar and
  wind, `marginal_cost` for every generator, `p_set` for every load.
- `sparse`: `broadcast` plus `ramp_limit_up` and `ramp_limit_down` (both
  `missing: absent` in the spec) as hourly series on 10% of generators.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pypsa

DENSITIES = ("series", "broadcast", "sparse")
CARRIERS = {"solar": 0.0, "wind": 0.0, "gas": 60.0}
SEED = 0


def _profiles(
    rng: np.random.Generator, hours: np.ndarray, n: int, kind: str
) -> np.ndarray:
    phase = rng.uniform(0, 2 * np.pi, n)
    if kind == "solar":
        day = np.clip(np.sin(2 * np.pi * (hours[:, None] % 24 - 6) / 24), 0, None)
        return day * rng.uniform(0.6, 1.0, n)
    if kind == "wind":
        slow = 0.5 + 0.3 * np.sin(2 * np.pi * hours[:, None] / 168 + phase)
        return np.clip(slow + 0.15 * rng.standard_normal((len(hours), n)), 0, 1)
    return 1 + 0.2 * np.sin(2 * np.pi * hours[:, None] / 24 + phase)


def network(buses: int, snapshots: int, density: str = "series") -> pypsa.Network:
    if density not in DENSITIES:
        msg = f"unknown density {density!r}, choose one of {DENSITIES}"
        raise ValueError(msg)
    rng = np.random.default_rng(SEED)
    n = pypsa.Network()
    sns = pd.date_range("2030-01-01", periods=snapshots, freq="h")
    n.set_snapshots(sns)
    hours = np.arange(snapshots, dtype=float)

    n.add("Carrier", ["AC", "DC", "battery", *CARRIERS])
    bus = pd.Index([f"bus{i}" for i in range(buses)])
    angle = 2 * np.pi * np.arange(buses) / buses
    n.add("Bus", bus, x=np.cos(angle), y=np.sin(angle), carrier="AC")

    ring = np.arange(buses)
    chords = rng.integers(0, buses, (buses // 2, 2))
    chords = chords[chords[:, 0] != chords[:, 1]]
    ends = np.vstack([np.c_[ring, (ring + 1) % buses], chords])
    n.add(
        "Line",
        [f"line{i}" for i in range(len(ends))],
        bus0=bus[ends[:, 0]],
        bus1=bus[ends[:, 1]],
        x=rng.uniform(0.05, 0.3, len(ends)),
        r=0.01,
        s_nom=rng.uniform(200, 800, len(ends)),
        carrier="AC",
    )

    pairs = rng.integers(0, buses, (buses // 5, 2))
    pairs = pairs[pairs[:, 0] != pairs[:, 1]]
    n.add(
        "Link",
        [f"link{i}" for i in range(len(pairs))],
        bus0=bus[pairs[:, 0]],
        bus1=bus[pairs[:, 1]],
        p_nom=rng.uniform(100, 500, len(pairs)),
        p_min_pu=-1,
        efficiency=0.97,
        marginal_cost=0.5,
        carrier="DC",
    )

    load = rng.uniform(100, 400, buses)
    p_set = load * _profiles(rng, hours, buses, "load")
    n.add(
        "Load",
        bus + " load",
        bus=bus,
        p_set=pd.DataFrame(p_set, sns, bus + " load") if density == "series" else load,
    )

    for carrier, cost in CARRIERS.items():
        names = bus + f" {carrier}"
        renewable = carrier != "gas"
        pu = (
            _profiles(rng, hours, buses, carrier)
            if renewable
            else np.ones((snapshots, buses))
        )
        mc = (cost + 1.0) * _profiles(rng, hours, buses, "load")
        if density == "series":
            p_max_pu = pd.DataFrame(pu, sns, names) if renewable else 1.0
            marginal_cost = pd.DataFrame(mc, sns, names)
        else:
            p_max_pu = pu.mean(axis=0)
            marginal_cost = mc.mean(axis=0)
        n.add(
            "Generator",
            names,
            bus=bus,
            carrier=carrier,
            p_nom=0 if renewable else 1.5 * load,
            p_nom_extendable=renewable,
            capital_cost=rng.uniform(5e4, 1e5, buses) if renewable else 0.0,
            p_max_pu=p_max_pu,
            marginal_cost=marginal_cost,
        )

    n.add(
        "StorageUnit",
        bus + " battery",
        bus=bus,
        carrier="battery",
        p_nom_extendable=True,
        capital_cost=rng.uniform(2e4, 4e4, buses),
        max_hours=4,
        efficiency_store=0.95,
        efficiency_dispatch=0.95,
        cyclic_state_of_charge=True,
    )

    if density == "sparse":
        gens = n.c.generators.static.index
        some = gens[rng.choice(len(gens), max(1, len(gens) // 10), replace=False)]
        limits = rng.uniform(0.2, 0.8, (snapshots, len(some)))
        n.c.generators.dynamic["ramp_limit_up"] = pd.DataFrame(limits, sns, some)
        n.c.generators.dynamic["ramp_limit_down"] = pd.DataFrame(
            limits[::-1].copy(), sns, some
        )
    return n
