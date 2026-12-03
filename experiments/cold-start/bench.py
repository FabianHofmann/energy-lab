import json
import sys
import time

t0 = time.perf_counter()
import pypsa

t1 = time.perf_counter()
n = pypsa.Network(sys.argv[1])
n.snapshots
for c in n.components:
    c.static
t2 = time.perf_counter()
n.optimize.create_model()
t3 = time.perf_counter()
print(json.dumps({"import": t1 - t0, "load": t2 - t1, "model": t3 - t2, "total": t3 - t0}))
