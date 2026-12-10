from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pypsa

EXAMPLES = Path(__file__).resolve().parents[2] / "repos" / "PyPSA" / "examples" / "networks"


def example(name: str) -> pypsa.Network:
    return pypsa.Network(str(EXAMPLES / name / f"{name}.nc"))


def sliced(n: pypsa.Network, snapshots: int) -> pypsa.Network:
    n.set_snapshots(n.snapshots[:snapshots])
    return n


def single_bus(snapshots: int, load: Any) -> pypsa.Network:
    n = pypsa.Network(snapshots=range(snapshots))
    n.add("Bus", "bus")
    n.add("Load", "load", bus="bus", p_set=load)
    return n


def three_bus() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2020-01-01", periods=6, freq="2h"))
    n.snapshot_weightings.loc[:, :] = 2.0
    n.add("Bus", ["a", "b", "c"])
    n.add("Generator", "coal", bus="a", p_nom=30, marginal_cost=10)
    n.add(
        "Generator",
        "wind",
        bus="b",
        p_nom_extendable=True,
        capital_cost=60,
        marginal_cost=0.1,
        p_max_pu=[0.9, 0.1, 0.8, 0.2, 0.6, 0.0],
    )
    n.add("Generator", "peaker", bus="c", p_nom=20, p_min_pu=0.25, marginal_cost=50)
    n.add("Load", "demand", bus="c", p_set=[50, 60, 70, 40, 55, 65])
    n.add("Link", "ac", bus0="a", bus1="c", p_nom=25, efficiency=0.9, marginal_cost=0.2)
    n.add(
        "Link",
        "dc",
        bus0="b",
        bus1="c",
        p_nom_extendable=True,
        capital_cost=5,
        efficiency=0.95,
        marginal_cost=[0.3, 0.5, 0.2, 0.6, 0.4, 0.1],
    )
    n.add(
        "Store",
        "battery",
        bus="c",
        e_nom_extendable=True,
        capital_cost=2,
        e_cyclic=True,
        max_hours=4,
    )
    n.add("Store", "tank", bus="b", e_nom=30, e_initial=10)
    return n


def model_energy_no_storage_unit() -> pypsa.Network:
    n = example("model-energy")
    n.remove("StorageUnit", n.c.storage_units.static.index)
    n.c.generators.static.loc[["wind", "solar"], "marginal_cost"] = [0.01, 0.02]
    n.c.links.static.loc[["electrolysis", "turbine"], "marginal_cost"] = [0.001, 0.002]
    return n


def capacity_set() -> pypsa.Network:
    n = three_bus()
    n.c.generators.static.loc["wind", "p_nom_set"] = 90
    n.c.stores.static.loc["battery", "e_nom_set"] = 40
    return n


def three_bus_committable() -> pypsa.Network:
    n = three_bus()
    n.c.generators.static.loc["peaker", "committable"] = True
    return n


def three_bus_committable_extendable() -> pypsa.Network:
    n = three_bus()
    n.c.generators.static.loc[["peaker", "wind"], "committable"] = True
    n.c.generators.static.loc["wind", "p_min_pu"] = 0.3
    return n


def ac_dc_meshed() -> pypsa.Network:
    return example("ac-dc-meshed")


def meshed_transformer() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(["now"])
    n.add("Bus", ["b0", "b1", "b2"], v_nom=380.0)
    n.add("Line", "l01", bus0="b0", bus1="b1", x=0.5, r=0.01, s_nom=2000)
    n.add("Line", "l12", bus0="b1", bus1="b2", x=1.0, r=0.02, s_nom=2000)
    n.add(
        "Transformer",
        "t02",
        bus0="b0",
        bus1="b2",
        x=2.0,
        r=0.05,
        s_nom=2000,
        phase_shift=0.15,
    )
    n.add("Generator", "g0", bus="b0", p_nom=1000, marginal_cost=5)
    n.add("Generator", "g2", bus="b2", p_nom=1000, marginal_cost=10)
    n.add("Load", "load", bus="b2", p_set=800)
    return n


def scigrid_de_4h() -> pypsa.Network:
    n = sliced(example("scigrid-de"), 4)
    n.c.lines.static.loc[["316", "527", "602"], "s_nom"] = 1715
    return n


def storage_hvdc() -> pypsa.Network:
    return example("storage-hvdc")


def model_energy_240h() -> pypsa.Network:
    return sliced(example("model-energy"), 240)


def multiport_process() -> pypsa.Network:
    n = pypsa.Network(snapshots=range(3))
    n.add("Carrier", ["AC", "H2", "heat", "electrolyser"])
    n.add("Bus", ["elec", "h2", "heat"], carrier=["AC", "H2", "heat"])
    n.add("Generator", "gen", bus="elec", carrier="AC", p_nom=200, marginal_cost=10)
    n.add(
        "Process",
        "electrolyser",
        bus0="elec",
        bus1="h2",
        bus2="heat",
        carrier="electrolyser",
        rate0=-1,
        rate1=0.7,
        rate2=0.2,
        p_nom_extendable=True,
        capital_cost=5,
    )
    n.add("Load", "h2_load", bus="h2", carrier="H2", p_set=[50, 60, 40])
    n.add("Load", "heat_load", bus="heat", carrier="heat", p_set=5)
    n.add("Generator", "heat_sink", bus="heat", carrier="heat", p_nom=100, sign=-1)
    return n


def multilink() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(range(10))
    n.add("Bus", ["bus", "transport", "diesel", "hydrogen", "co2 stored", "gas"])
    n.add("Carrier", "co2", co2_emissions=-1.0)
    n.add("Bus", "co2 atmosphere", carrier="co2")
    n.add("Load", "load", bus="bus", p_set=1.0)
    n.add("Load", "transport", bus="transport", p_set=1.0)
    n.add("Store", "diesel", bus="diesel", e_cyclic=True, e_nom=1000.0)
    n.add("Store", "hydrogen", bus="hydrogen", e_cyclic=True, e_nom=1000.0)
    n.add("Store", "co2 atmosphere", bus="co2 atmosphere", e_nom=1000, e_min_pu=-1)
    n.add("Store", "co2 stored", bus="co2 stored", e_nom=1000, e_min_pu=-1)
    n.add("Store", "gas", bus="gas", e_initial=50, e_nom=50, marginal_cost=20)
    n.add("Link", "electrolysis", bus0="bus", bus1="hydrogen", p_nom=2.0, efficiency=0.8)
    links = {
        "FT": dict(
            bus0="hydrogen",
            bus1="diesel",
            bus2="co2 stored",
            efficiency=1.0,
            efficiency2=-1,
            p_nom=4,
        ),
        "DAC": dict(
            bus0="bus",
            bus1="co2 stored",
            bus2="co2 atmosphere",
            efficiency=1,
            efficiency2=-1,
            p_nom=5.0,
        ),
        "diesel car": dict(
            bus0="diesel",
            bus1="transport",
            bus2="co2 atmosphere",
            efficiency=1.0,
            efficiency2=1.0,
            p_nom=2.0,
        ),
        "OCGT": dict(
            bus0="gas",
            bus1="bus",
            bus2="co2 atmosphere",
            efficiency=0.5,
            efficiency2=1,
            p_nom_extendable=True,
        ),
        "OCGT+CCS": dict(
            bus0="gas",
            bus1="bus",
            bus2="co2 stored",
            bus3="co2 atmosphere",
            efficiency=0.4,
            efficiency2=0.9,
            efficiency3=0.1,
            p_nom_extendable=True,
        ),
    }
    for name, attrs in links.items():
        n.add("Link", name, **attrs)
    for i, (cost, stored) in enumerate([(20.0, 40.0), (50.0, 15.0)]):
        n.add("Bus", f"biomass{i}")
        n.add(
            "Store",
            f"biomass-store{i}",
            bus=f"biomass{i}",
            e_nom_extendable=True,
            marginal_cost=cost,
            e_nom=stored,
            e_initial=stored,
        )
        n.add(
            "Link",
            f"biomass{i}",
            bus0=f"biomass{i}",
            bus1="bus",
            p_nom_extendable=True,
            efficiency=0.5,
        )
        n.add(
            "Link",
            f"biomass+CCS{i}",
            bus0=f"biomass{i}",
            bus1="bus",
            bus2="co2 stored",
            bus3="co2 atmosphere",
            p_nom_extendable=True,
            efficiency=0.4,
            efficiency2=1.0,
            efficiency3=-1,
        )
    n.add(
        "GlobalConstraint", "co2_limit", sense="<=", carrier_attribute="co2_emissions", constant=-50
    )
    return n


def unit_commitment() -> pypsa.Network:
    n = single_bus(6, [4000, 6000, 5000, 800, 3000, 7000])
    n.add(
        "Generator",
        "coal",
        bus="bus",
        committable=True,
        p_min_pu=0.3,
        marginal_cost=20,
        p_nom=10000,
        min_up_time=3,
        min_down_time=2,
        start_up_cost=5000,
        shut_down_cost=1000,
        ramp_limit_up=0.5,
        ramp_limit_down=0.5,
        ramp_limit_start_up=0.6,
        ramp_limit_shut_down=0.6,
    )
    n.add(
        "Generator",
        "gas",
        bus="bus",
        committable=True,
        p_min_pu=0.1,
        marginal_cost=70,
        p_nom=5000,
        up_time_before=0,
        min_up_time=2,
        start_up_cost=500,
    )
    n.add("Generator", "peak", bus="bus", marginal_cost=500, p_nom=10000)
    return n


def unit_commitment_link() -> pypsa.Network:
    n = pypsa.Network(snapshots=range(4))
    n.add("Bus", ["gas", "electricity"])
    n.add("Generator", "gas", bus="gas", marginal_cost=10, p_nom=20000)
    n.add(
        "Link",
        "OCGT",
        bus0="gas",
        bus1="electricity",
        committable=True,
        p_min_pu=0.1,
        efficiency=0.5,
        up_time_before=0,
        min_up_time=3,
        start_up_cost=3333,
        p_nom=12000,
    )
    n.add("Generator", "wind", bus="electricity", p_nom=800)
    n.add("Load", "load", bus="electricity", p_set=[4000, 6000, 800, 5000])
    return n


def unit_commitment_linearized() -> pypsa.Network:
    load = np.repeat([500.0, 600.0, 800.0, 1000.0, 700.0, 600.0], [5, 5, 5, 5, 10, 10])
    n = single_bus(40, list(load))
    for i in range(40):
        rng = np.random.default_rng(i + 1)
        unit: dict[str, Any] = {
            "p_min_pu": rng.integers(1, 5) / 10,
            "marginal_cost": rng.integers(1, 11) * 10,
            "min_up_time": rng.integers(0, 6),
            "min_down_time": rng.integers(0, 6),
            "p_nom": rng.integers(1, 10) * 5,
            "start_up_cost": rng.integers(1, 5) * 100,
        }
        shut_down_cost = rng.integers(1, 5) * 100 if i >= 20 else unit["start_up_cost"]
        n.add(
            "Generator",
            f"{i}",
            bus="bus",
            committable=True,
            up_time_before=0,
            shut_down_cost=shut_down_cost,
            **unit,
        )
    return n


def ramping() -> pypsa.Network:
    n = single_bus(12, [400, 600, 500, 800] * 3)
    for name, up, down, cost in [("coal", 0.1, 0.3, 20), ("gas", 0.5, 0.5, 40)]:
        n.add(
            "Generator",
            name,
            bus="bus",
            ramp_limit_up=up,
            ramp_limit_down=down,
            marginal_cost=cost,
            capital_cost=200,
            p_nom=1000,
        )
    return n


def ramping_extendable_link() -> pypsa.Network:
    n = ramping()
    n.c.generators.static.loc["gas", "p_nom"] = 300
    n.add("Bus", "remote")
    n.add(
        "Generator",
        "remote wind",
        bus="remote",
        p_nom_extendable=True,
        capital_cost=10,
        p_max_pu=[1.0, 0.2, 0.9, 0.1] * 3,
    )
    n.add(
        "Generator",
        "ext gas",
        bus="bus",
        p_nom_extendable=True,
        capital_cost=30,
        marginal_cost=35,
        ramp_limit_up=0.25,
        ramp_limit_down=0.25,
    )
    n.add(
        "Link",
        "hvdc",
        bus0="remote",
        bus1="bus",
        p_nom=300,
        ramp_limit_up=0.2,
        ramp_limit_down=0.2,
    )
    return n


def process_ramp() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.add("Bus", ["electricity", "hydrogen"])
    n.add("Generator", "gen", bus="electricity", p_nom=100, marginal_cost=10)
    n.add("Load", "h2_demand", bus="hydrogen", p_set=[5, 10, 5])
    n.add(
        "Process",
        "electrolyser",
        bus0="electricity",
        bus1="hydrogen",
        rate0=-1,
        rate1=0.8,
        p_nom=50,
        ramp_limit_up=0.5,
        ramp_limit_down=0.5,
    )
    return n


def modular() -> pypsa.Network:
    n = single_bus(4, [4000, 5000, 6000, 800])
    n.add(
        "Generator",
        "gas",
        bus="bus",
        p_nom_extendable=True,
        marginal_cost=10,
        p_nom_max=5000,
        p_nom_mod=1000,
    )
    n.add(
        "Store",
        "Store_unit",
        bus="bus",
        e_nom_extendable=True,
        e_nom_max=2000,
        e_nom_mod=100,
        capital_cost=100,
    )
    return n


def country_network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(range(4))
    n.add("Carrier", ["solar", "solar-hsat", "onwind", "gas"])
    n.add("Bus", ["DE0", "DE1", "FR0"], country=["DE", "DE", "FR"])
    n.add("Line", "DE0-DE1", bus0="DE0", bus1="DE1", x=0.1, s_nom=20)
    n.add("Line", "DE1-FR0", bus0="DE1", bus1="FR0", x=0.1, s_nom=20)
    loads = n.c.buses.static.index + " load"
    demand = [[80, 60, 50], [90, 70, 60], [100, 80, 70], [70, 50, 40]]
    n.add(
        "Load",
        loads,
        bus=n.c.buses.static.index,
        p_set=pd.DataFrame(demand, index=n.snapshots, columns=loads),
    )
    availability = {
        "solar": [0, 0.5, 0.9, 0.2],
        "solar-hsat": [0, 0.6, 1.0, 0.3],
        "onwind": [0.6, 0.2, 0.4, 0.8],
    }
    cost = {"solar": 30, "solar-hsat": 45, "onwind": 70}
    for carrier, pu in availability.items():
        names = n.c.buses.static.index + " " + carrier
        n.add(
            "Generator",
            names,
            bus=n.c.buses.static.index,
            carrier=carrier,
            p_nom_extendable=True,
            capital_cost=cost[carrier] * np.array([1.0, 1.1, 1.2]),
            p_max_pu=pd.DataFrame(dict.fromkeys(names, pu), index=n.snapshots),
        )
    gas = n.c.buses.static.index + " gas"
    n.add(
        "Generator",
        gas,
        bus=n.c.buses.static.index,
        carrier="gas",
        p_nom=500,
        marginal_cost=[100, 110, 120],
    )
    return n


def capacity_limits() -> pypsa.Network:
    n = country_network()
    gens = n.c.generators.static
    gens.loc["DE0 onwind", ["p_nom_min", "p_nom_max"]] = [15.0, 40.0]
    gens.loc["FR0 solar", "p_nom_max"] = 30.0
    gens.loc["DE1 solar-hsat", "p_nom_set"] = 25.0
    gens.loc["FR0 gas", "p_min_pu"] = 0.05
    n.c.generators.dynamic.p_min_pu["DE1 gas"] = [0.0, 0.1, 0.2, 0.0]
    n.c.lines.static.loc[
        "DE1-FR0", ["s_nom_extendable", "s_nom_min", "s_nom_max", "capital_cost"]
    ] = [True, 20.0, 60.0, 5.0]
    n.c.lines.static.loc["DE0-DE1", "s_max_pu"] = 0.8
    n.add(
        "Link",
        "DE0-FR0",
        bus0="DE0",
        bus1="FR0",
        p_nom=15,
        p_min_pu=-1,
        p_max_pu=[1.0, 0.5, 1.0, 0.5],
    )
    n.add(
        "Store",
        "FR0 battery",
        bus="FR0",
        e_nom_extendable=True,
        e_nom_min=5,
        e_nom_max=50,
        capital_cost=3,
        e_cyclic=True,
        e_min_pu=[0.0, 0.1, 0.2, 0.0],
        e_max_pu=0.9,
    )
    return n


def ac_dc_meshed_operational_limit() -> pypsa.Network:
    n = example("ac-dc-meshed")
    n.remove("GlobalConstraint", n.c.global_constraints.static.index)
    n.add(
        "GlobalConstraint",
        "gas_limit",
        type="operational_limit",
        carrier_attribute="gas",
        constant=30_000,
    )
    return n


def storage_hvdc_operational_limit() -> pypsa.Network:
    n = example("storage-hvdc")
    n.remove("GlobalConstraint", n.c.global_constraints.static.index)
    n.add(
        "GlobalConstraint",
        "battery_limit",
        type="operational_limit",
        carrier_attribute="battery",
        constant=5_000,
    )
    n.c.storage_units.static["state_of_charge_initial"] = 1_000
    n.c.storage_units.static.p_nom_extendable = True
    n.c.storage_units.static.cyclic_state_of_charge = False
    return n


def ac_dc_meshed_transmission_limits() -> pypsa.Network:
    n = example("ac-dc-meshed")
    n.c.lines.static["length"] = 100.0
    n.add(
        "GlobalConstraint",
        "ac_volume",
        type="transmission_volume_expansion_limit",
        carrier_attribute="AC",
        sense="<=",
        constant=450_000,
    )
    n.add(
        "GlobalConstraint",
        "dc_cost",
        type="transmission_expansion_cost_limit",
        carrier_attribute="DC",
        sense="<=",
        constant=600,
    )
    n.add(
        "GlobalConstraint",
        "gas_cap",
        type="tech_capacity_expansion_limit",
        carrier_attribute="gas",
        sense="<=",
        constant=300,
    )
    return n


def piecewise_costs() -> pypsa.Network:
    n = single_bus(2, [80, 230])
    n.add("Generator", "flat", bus="bus", p_nom=100, marginal_cost=50)
    n.add(
        "Generator",
        "curve",
        bus="bus",
        p_nom=100,
        marginal_cost={0.0: 0.0, 0.1: 60.0, 0.5: 35.0, 1.0: 100.0},
    )
    n.add(
        "Generator",
        "build",
        bus="bus",
        p_nom_extendable=True,
        p_nom_max=100,
        marginal_cost=10,
        capital_cost=pd.DataFrame(
            {"p_nom": [0.0, 10, 50, 100.0], "capital_cost": [0.0, 1, 1.5, 2.0]}
        ),
    )
    return n


def piecewise_convex_marginal() -> pypsa.Network:
    n = pypsa.Network()
    n.add("Bus", "bus0")
    n.add(
        "Generator",
        "gen",
        bus="bus0",
        p_nom=100,
        marginal_cost=pd.DataFrame({"p_pu": [0.0, 0.5, 1.0], "marginal_cost": [0.0, 1.0, 4.0]}),
    )
    n.add("Load", "load", bus="bus0", p_set=50)
    return n


def piecewise_convex_capital() -> pypsa.Network:
    n = pypsa.Network()
    n.add("Bus", "bus0")
    n.add(
        "Generator",
        "gen",
        bus="bus0",
        p_nom_extendable=True,
        p_nom_max=100,
        capital_cost=pd.DataFrame({"p_nom": [0.0, 50.0, 100.0], "capital_cost": [0.0, 2.0, 4.0]}),
    )
    n.add("Load", "load", bus="bus0", p_set=50)
    return n


def maintenance_partial() -> pypsa.Network:
    n = single_bus(10, 50)
    n.add(
        "Generator",
        "gen",
        bus="bus",
        p_nom=100,
        marginal_cost=10,
        maintainable=True,
        maintenance_duration=2,
        maintenance_pu=0.5,
    )
    n.add("Generator", "backup", bus="bus", p_nom=100, marginal_cost=100)
    return n


def maintenance_extendable() -> pypsa.Network:
    n = single_bus(10, 80)
    n.add(
        "Generator",
        "gen",
        bus="bus",
        p_nom_extendable=True,
        p_nom_min=50,
        p_nom_max=200,
        capital_cost=1,
        marginal_cost=10,
        maintainable=True,
        maintenance_duration=2,
    )
    n.add("Generator", "backup", bus="bus", p_nom=200, marginal_cost=100)
    return n


def maintenance_process() -> pypsa.Network:
    n = pypsa.Network(snapshots=range(10))
    n.add("Bus", ["bus", "bus1"])
    n.add("Generator", "gen", bus="bus", p_nom=200, marginal_cost=10)
    n.add(
        "Process",
        "process",
        bus0="bus",
        bus1="bus1",
        p_nom=100,
        maintainable=True,
        maintenance_duration=2,
    )
    n.add("Generator", "backup", bus="bus1", p_nom=100, marginal_cost=100)
    n.add("Load", "load", bus="bus1", p_set=50)
    return n


def multi_period_network(storage: bool = False, scenarios: bool = False) -> pypsa.Network:
    n = pypsa.Network(snapshots=range(10))
    n.investment_periods = [2020, 2030, 2040, 2050]
    n.add("Carrier", ["gencarrier", "AC"])
    n.add("Bus", [1, 2], carrier="AC")
    for i, period in enumerate(n.investment_periods):
        factor = (10 + i) / 10
        n.add(
            "Generator",
            [f"gen1-{period}", f"gen2-{period}"],
            bus=[1, 2],
            lifetime=30,
            build_year=period,
            capital_cost=[100 / factor, 100 * factor],
            marginal_cost=[i + 2, i + 1],
            p_nom_extendable=True,
            carrier="gencarrier",
        )
        n.add(
            "Line",
            f"line-{period}",
            bus0=1,
            bus1=2,
            length=1,
            build_year=period,
            lifetime=40,
            capital_cost=30 + i,
            x=0.0001,
            r=0.001,
            s_nom_extendable=True,
            carrier="AC",
        )
    load = np.tile(np.arange(100.0, 110.0), len(n.investment_periods))
    n.add("Load", ["load1", "load2"], bus=[1, 2])
    n.c.loads.dynamic.p_set = pd.DataFrame({"load1": load, "load2": load}, index=n.snapshots)
    if storage:
        n.remove("Generator", n.c.generators.static.query('bus == "1"').index)
        n.c.generators.static.capital_cost *= 5
        for i, period in enumerate(n.investment_periods):
            n.add(
                "StorageUnit",
                f"sto1-{period}",
                bus=1,
                lifetime=30,
                build_year=period,
                capital_cost=100 / (10 + i),
                marginal_cost=i,
                p_nom_extendable=True,
            )
    if scenarios:
        n.set_scenarios({"high": 0.6, "low": 0.4})
        p_set = n.c.loads.dynamic.p_set
        p_set.loc[:, "high"] = (p_set.loc[:, "high"] * 1.3).to_numpy()
        p_set.loc[:, "low"] = (p_set.loc[:, "low"] * 0.7).to_numpy()
    return n


def multi_period() -> pypsa.Network:
    return multi_period_network()


def multi_period_storage_stochastic() -> pypsa.Network:
    return multi_period_network(storage=True, scenarios=True)


def ac_dc_meshed_stochastic() -> pypsa.Network:
    n = example("ac-dc-meshed")
    n.set_scenarios({"low": 0.3, "high": 0.7})
    p_set = n.c.loads.dynamic.p_set
    p_set.loc[:, "high"] = (p_set.loc[:, "high"] * 1.2).to_numpy()
    return n


def groups_ccl() -> pypsa.Network:
    n = country_network()
    n.groups.add("country", ["DE", "FR"])
    n.groups.add("ccl", keys=["country", "carrier"], **CCL_LIMITS)
    return n


def ac_dc_meshed_full_load_hours() -> pypsa.Network:
    n = example("ac-dc-meshed")
    gas = n.c.generators.static.carrier == "gas"
    n.c.generators.static["full_load_hours_min"] = 0.0
    n.c.generators.static.loc[gas, "full_load_hours_min"] = (
        0.6 * n.snapshot_weightings.generators.sum()
    )
    return n


CCL_LIMITS: dict[str, list] = {
    "country": ["DE", "DE", "FR"],
    "carrier": ["solar", "onwind", "solar"],
    "min": [np.nan, 400.0, 0.0],
    "max": [100.0, np.nan, 50.0],
}
CCL = """
constraints:
  ccl_min:
    dims: [scenario, ccl]
    expression: sum(Generator_p_nom_ext, over=Generator, by=Generator_ccl[ccl]) >= ccl_min
  ccl_max:
    dims: [scenario, ccl]
    expression: sum(Generator_p_nom_ext, over=Generator, by=Generator_ccl[ccl]) <= ccl_max
"""
HALF = {
    "constraints": {
        "Generator_ext_p_upper": None,
        "Generator_p_half": {
            "dims": ["Generator", "scenario", "snapshot"],
            "where": "Generator_p_nom_extendable AND not Generator_committable AND Generator_activity_mask",
            "expression": "Generator_p <= 0.5 * Generator_p_max_pu * Generator_p_nom_ext",
        },
    }
}
FULL_LOAD_HOURS = """
parameters:
  Generator_full_load_hours_min:
    dims: [Generator]
constraints:
  Generator_full_load_hours:
    dims: [scenario, Generator]
    where: Generator_full_load_hours_min > 0 AND Generator_p_nom_extendable
    expression: >-
      sum(Generator_p * snapshot_weighting_generators, over=snapshot)
      >= Generator_full_load_hours_min * Generator_p_nom_ext
"""

NETWORKS: dict[str, Callable[[], pypsa.Network]] = {
    f.__name__: f
    for f in [
        three_bus,
        model_energy_no_storage_unit,
        capacity_set,
        three_bus_committable,
        three_bus_committable_extendable,
        ac_dc_meshed,
        meshed_transformer,
        scigrid_de_4h,
        storage_hvdc,
        model_energy_240h,
        multiport_process,
        multilink,
        unit_commitment,
        unit_commitment_link,
        unit_commitment_linearized,
        ramping,
        ramping_extendable_link,
        process_ramp,
        modular,
        capacity_limits,
        ac_dc_meshed_operational_limit,
        storage_hvdc_operational_limit,
        ac_dc_meshed_transmission_limits,
        piecewise_costs,
        piecewise_convex_marginal,
        piecewise_convex_capital,
        maintenance_partial,
        maintenance_extendable,
        maintenance_process,
        multi_period,
        multi_period_storage_stochastic,
        ac_dc_meshed_stochastic,
        groups_ccl,
        ac_dc_meshed_full_load_hours,
    ]
}
NETWORKS["ac_dc_meshed_half_override"] = ac_dc_meshed

OPTIONS: dict[str, dict[str, Any]] = {
    "unit_commitment_linearized": {"linearized_unit_commitment": True},
    "piecewise_convex_capital": {
        "piecewise_options": [
            {"component": "Generator", "attribute": "capital_cost", "sign": ">=", "method": "lp"}
        ]
    },
    "multi_period": {"multi_investment_periods": True},
    "multi_period_storage_stochastic": {"multi_investment_periods": True},
    "groups_ccl": {"overrides": [CCL]},
    "ac_dc_meshed_half_override": {"overrides": [HALF]},
    "ac_dc_meshed_full_load_hours": {"overrides": [FULL_LOAD_HOURS]},
}

SOURCES: dict[str, str] = {
    "three_bus": "test/test_flat_entity.py::three_bus",
    "model_energy_no_storage_unit": "test/test_flat_entity.py::model_energy",
    "capacity_set": "test/test_flat_entity.py::capacity_set",
    "three_bus_committable": "test/test_flat_entity.py::committable(three_bus(), 'peaker')",
    "three_bus_committable_extendable": "test/test_flat_entity.py::extendable_committable",
    "ac_dc_meshed": "pypsa.examples.ac_dc_meshed",
    "meshed_transformer": "test/test_lopf_basic_constraints.py::meshed_transformer_network(phase_shift=0.15)",
    "scigrid_de_4h": "test/_cases.py::scigrid_de",
    "storage_hvdc": "test/_cases.py::storage_hvdc",
    "model_energy_240h": "test/_cases.py::model_energy",
    "multiport_process": "test/_cases.py::multiport_process",
    "multilink": "test/test_lopf_multilink.py::n",
    "unit_commitment": "test/_cases.py::unit_commitment",
    "unit_commitment_link": "test/_cases.py::unit_commitment_link",
    "unit_commitment_linearized": "test/_cases.py::unit_commitment_linearized",
    "ramping": "test/test_lopf_rolling_horizon.py::get_network(committable=False), one window",
    "ramping_extendable_link": "built: ramping plus an extendable ramp-limited generator and a ramp-limited link",
    "process_ramp": "test/test_lopf_process.py::test_process_ramp_limits",
    "modular": "test/test_lopf_modularity.py::test_modular_components",
    "capacity_limits": "built: test/test_groups_optimization.py::n plus *_nom_min/max/set, *_pu limits",
    "ac_dc_meshed_operational_limit": "test/_cases.py::ac_dc_meshed_operational_limit",
    "storage_hvdc_operational_limit": "test/_cases.py::storage_hvdc_operational_limit",
    "ac_dc_meshed_transmission_limits": "built: ac_dc_meshed plus transmission volume, cost and tech capacity limits",
    "piecewise_costs": "test/_cases.py::piecewise_costs",
    "piecewise_convex_marginal": "test/test_lopf_piecewise_costs.py::convex_marginal_cost_network",
    "piecewise_convex_capital": "test/test_lopf_piecewise_costs.py::convex_capital_cost_network (method lp)",
    "maintenance_partial": "test/test_lopf_maintenance.py::test_partial_maintenance",
    "maintenance_extendable": "test/test_lopf_maintenance.py::test_extendable_maintainable",
    "maintenance_process": "test/test_lopf_maintenance.py::test_process_maintenance",
    "multi_period": "test/_cases.py::multi_period",
    "multi_period_storage_stochastic": "test/_cases.py::multi_period_storage_stochastic",
    "ac_dc_meshed_stochastic": "test/_cases.py::ac_dc_meshed_stochastic",
    "groups_ccl": "test/test_groups_optimization.py::test_ccl_of_pypsa_eur",
    "ac_dc_meshed_half_override": "test/test_optimization_overrides.py::test_an_override_changes_the_optimum",
    "ac_dc_meshed_full_load_hours": "test/test_optimization_overrides.py::test_an_added_parameter_reads_a_static_column",
}

FEATURES: dict[str, list[str]] = {
    "f00_core": [
        "three_bus",
        "model_energy_no_storage_unit",
        "capacity_set",
        "three_bus_committable",
        "three_bus_committable_extendable",
    ],
    "f01_passive_branch": ["ac_dc_meshed", "meshed_transformer", "scigrid_de_4h"],
    "f02_storage_unit": ["storage_hvdc", "model_energy_240h"],
    "f03_multiport": ["multiport_process", "multilink"],
    "f04_commitment": ["unit_commitment", "unit_commitment_link", "unit_commitment_linearized"],
    "f05_ramping": ["ramping", "ramping_extendable_link", "process_ramp"],
    "f06_capacity": ["modular", "capacity_limits"],
    "f07_global_constraints": [
        "ac_dc_meshed_operational_limit",
        "storage_hvdc_operational_limit",
        "ac_dc_meshed_transmission_limits",
    ],
    "f08_piecewise": ["piecewise_costs", "piecewise_convex_marginal", "piecewise_convex_capital"],
    "f09_maintenance": ["maintenance_partial", "maintenance_extendable", "maintenance_process"],
    "f10_periods_scenarios": [
        "multi_period",
        "multi_period_storage_stochastic",
        "ac_dc_meshed_stochastic",
    ],
    "f11_groups_overrides": [
        "groups_ccl",
        "ac_dc_meshed_half_override",
        "ac_dc_meshed_full_load_hours",
    ],
}

FEATURE_OF: dict[str, str] = {name: f for f, names in FEATURES.items() for name in names}

assert set(FEATURE_OF) == set(NETWORKS) == set(SOURCES)
assert set(OPTIONS) <= set(NETWORKS)
