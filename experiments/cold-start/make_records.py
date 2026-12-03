import sys
from pathlib import Path

import pypsa

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
for name in ["ac_dc_meshed", "scigrid_de", "storage_hvdc"]:
    n = getattr(pypsa.examples, name)()
    n.export_to_datarecord(out / name)
    print(name, len(n.buses), len(n.snapshots))
