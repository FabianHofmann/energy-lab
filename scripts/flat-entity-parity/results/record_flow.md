# Where the flat route's write and read go: hop by hop
37 nodes, `proxy(37, s, seed=0)`; PyPSA e13b46ba, linopy 3a6f4b53, datarecord 8da6aebd, mathspec 9a9ac290, DuckDB 2.0.0; 4 cores.
Data: `record_flow.json` (hops, totals, query bench), raw `record_flow.jsonl`; script `../record_flow.py`, notes `../record_flow_notes.json`.

**BLUF.** The time is a fixed cost per DuckDB statement, not data volume. Read spends 12.3 s of 16.6 s planning and running the `tables()` parameter queries on the `WorkingRecord`. On a plain `Record` holding the same rows, `tables()` takes 3.0 s instead of 12.7 s (measured, 8760). Each query plan has 271 operators, and DuckDB's optimizer alone takes 0.14 s per query. On a plain `Record` holding the same data the plan has 28 operators and optimizes in 0.002 s. Write spends 2.3 s binding 5138 relations and 1.3 s running 607 small check queries. From 168 to 8760 snapshots (0.3 → 15.8 MB of series, 7.7 → 391 MB of Arrow) write grows by 0.2 s and read by 0.4 s.

## Method
Each hop is a set of functions wrapped by monkeypatching in a fresh process. Its time excludes the hops it calls. Values are the median of 3 processes per size, without cProfile. One extra run per size swaps `duckdb._seam.bind`/`submit` for timed copies, which counts binds (DuckDB 2.0's Python relation API binds every derived relation) and statements run. `con.execute` (COPY, CREATE TABLE) is C code and is not counted. A third run plans and runs `marginal_cost`, `p_max_pu` and `efficiency` with `PRAGMA profiling_mode='detailed'`, on the `WorkingRecord` and on the same data written back through `Workspace.write(working, uri)`. A fourth run times the whole `tables()` on both records.
Phase totals (write = `open_network` + `as_one_scenario`; read = `contract` + `sources`): write 5.99 / 6.18 s, read 16.18 / 16.57 s at 168 / 8760. Unaccounted: write −0.06 / 0.00 s, read 0.02 / 0.07 s (<1 %). This machine runs about 7 % faster than for `measure.md`.

## Hops (s at 168 / 8760; runs at 8760)
| phase | hop | runs | s 168 | s 8760 | DuckDB at 8760 |
|---|---|---:|---:|---:|---|
| write | `to_datarecord` (lazy) + `to_spec` + `widened` | 1 | 0.54 | 0.55 | 14 binds |
| write | build source relations (pandas → Arrow list → relation) | 116 | 0.35 | 0.33 | 553 binds |
| write | validate shapes, cast | 116 | 0.39 | 0.37 | 406 binds, 98 runs |
| write | execute + write Parquet (11.6 MB at 8760) | 116 | 0.34 | 0.47 | COPY |
| write | read files back, loop | 116 | 0.55 | 0.55 | 499 binds |
| write | `refuse_twice` (axes + attributes) | 116 | 0.64 | 0.69 | 464 binds, 232 runs |
| write | fold axes | 3 | 0.19 | 0.18 | 260 binds, 38 runs |
| write | `_refuse_unordered` (unsettled pairs) | 109 | 0.25 | 0.25 | 218 binds, 109 runs |
| write | `refuse_unheld` | 110 | 1.33 | 1.35 | 1906 binds, 110 runs |
| write | owner map rows, manifest, open `Record` | 1 | 0.10 | 0.13 | 29 binds |
| write | `WorkingRecord.__init__` (+ 240 staging tables, axis copies) | 1 | 1.28 | 1.22 | 694 binds; 469 tables |
| write | `as_one_scenario` | 1 | 0.09 | 0.09 | 92 binds |
| read | `contract` | 1 | 0.10 | 0.11 | – |
| read | prepare: `as_subsets`, `as_members` | 3 | 1.22 | 1.24 | 842 binds, 15 runs |
| read | flags + entries, dimension labels | 1 + 19 | 0.22 | 0.21 | 20 runs |
| read | breakpoint count (`_longest`) | 9 queries | 1.13 | 1.12 | 9 runs, 1.10 s |
| read | plan attribute fold (`_read`, layers, axes, settle, project) | 95–222 | 3.40 | 3.39 | 2764 binds 2.04 s |
| read | plan owner-map fold (`_owners_of`) | 80 | 2.21 | 2.19 | 1495 binds 1.67 s |
| read | optimise + run parameter query | 100 | 6.43 | 6.73 | 100 runs |
| read | route-derived tables | 1 | 1.46 | 1.51 | 565 binds, 35 runs |

## Why the three slowest hops are slow (measured unless marked)
1. **Run parameter query, 6.4–6.7 s.** For `marginal_cost`, DuckDB's own profile shows the time is planning, not data:

```
                 WorkingRecord   plain Record (same rows: 37296 / 1944720)
SQL text         26535 chars     4426 chars    (115 vs 26 SELECTs, 14 vs 0 anti-joins)
operators        271             28            (116 PROJECTION, 38 TABLE_SCAN, 36 HASH_JOIN, 18 ORDER_BY, 15 UNION)
binding          0.008 s         0.001 s
optimizer        0.147 s         0.002 s       (top: projection_pullup 0.030, cte_inlining 0.028, common_subplan 0.021)
operators time   0.037 s         0.003 s       at 168
                 0.123 s         0.077 s       at 8760
query wall       0.21 / 0.29 s   0.014 / 0.09 s   at 168 / 8760
```
2. **Plan the folds in Python, 5.6 s.** Every `.project`/`.filter`/`.join` binds a new relation, and the `WorkingRecord` builds big plans. `_fixed` is true there, so `_owners` (record.py:1088–1110) plans each attribute for ranking across both layers and every way a dimension can be stored. `_owners_of` (record.py:1041 → owner_map.py:1009) folds the staged owner tables onto the frozen owner map again for each attribute. That costs about 19 binds per attribute and makes up 14.5 kB of the 23.5 kB attribute SQL. On the plain record the same owner map is a 266-character filtered table scan.
3. **`refuse_unheld`, 1.3 s.** For each of the 110 attribute files it anti-joins every labelled column against its axis: about 17 relations and one query per file. The time does not grow from 168 to 8760, so binding and statement overhead dominate, not the label scan. With `refuse_twice` and `_refuse_unordered`, the write checks cost 2.3 s.

Also measured: `WorkingRecord.__init__` creates 469 tables up front and costs 1.3 s. `_longest` runs 9 full folds (0.12 s each) to count breakpoints of curves that do not exist. Writing the `WorkingRecord` back as a plain record takes 23.4 s at both sizes, so committing the staged edits is no fix today.
Correction to the earlier bench in `measure.md`: the record read back from the URI held no staged scenario, so its queries returned 0 rows. With the edits written in (above), the plain record is still 15× faster (0.21 → 0.014 s).

## Fixes, in order of payoff
- **PyPSA** (`network/io/datarecord`, `optimization/flat`): emit the base scenario, subset axes and group members in `to_datarecord`'s source. Then read the plain `Record` that `Workspace.write` returns, with no `WorkingRecord`. Measured: `tables()` drops from 12.3 to 2.4 s at 168 and from 12.7 to 3.0 s at 8760, with the same rows (mode `tables`). Inferred: it also removes 1.3 s of `WorkingRecord.__init__` and most of prepare (1.2 s).
- **datarecord** `resolve/record.py`, `resolve/owner_map.py`: if the staged layer holds no rows of an attribute, plan that attribute as on the frozen record (filtered owner-map scan, no ranking). This keeps `WorkingRecord` reads fast for other callers (inferred).
- **datarecord** `store/write.py`: batch `refuse_unheld`, `refuse_twice` and `_refuse_unordered` into one query per dimension or check, not one per file. Saves up to about 2 s (inferred).
- **datarecord** `mutable.py:437`: create staging tables lazily. `tools/mathspec.py:358`: skip `_longest` for attributes whose owner-map `breakpoints` flag is false.
