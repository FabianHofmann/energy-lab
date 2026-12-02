import duckdb
import pandas as pd

import linopy

snapshots = pd.Index(pd.date_range("2030-01-01", periods=2, freq="h"), dtype=object)
table = duckdb.sql(
    "SELECT * FROM (VALUES (TIMESTAMP '2030-01-01 00:00', 1.0),"
    " (TIMESTAMP '2030-01-01 01:00', 2.0)) t(snapshot, p)"
)

print(linopy.from_long(table.df(), coords={"snapshot": snapshots}).values)
print(linopy.from_long(table, coords={"snapshot": snapshots}).values)
