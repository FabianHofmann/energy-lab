import json
import sys

import pandas as pd

rows = [json.loads(line) for line in open(sys.argv[1])]
df = pd.json_normalize(rows)
df.columns = [c.removeprefix("t.") for c in df.columns]
table = df.groupby(["record", "cfg"])[["import", "load", "model", "total"]].min()
print(table.round(2).reindex(["v2", "pr1045", "head"], level="cfg").to_markdown())
