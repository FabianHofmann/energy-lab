# Build cost of the flat route against v2

PyPSA `exp/flat-entity-parity` e13b46ba, linopy 3a6f4b53, datarecord 8da6aebd,
mathspec 9a9ac290. Machine: 4 cores, 15 GiB, one process at a time.

## Method

- Network: `proxy(nodes, snapshots, seed=0)`, unchanged. The flat route takes it as it is.
- Each run is a fresh process (`measure.py`), killed when its RSS passes 11 GiB. Median of 3 runs; spread (min–max) shown where it exceeds 5 %.
- Peak = VmHWM, reset before each phase; held = VmRSS after `gc.collect()` at the end. Times exclude building the network (`proxy`).
- v2 time = `n.optimize.create_model()`. Flat time = write the record + read it into tables (`contract` + `sources`, which is `prepare()` record edits + datarecord `tables()` + `derived()` route tables) + `Model.from_spec`.
- Parity at 37 × 168, both solved with HiGHS (IPM; simplex took more than 12 min): objective v2 61225711937.965034, flat 61225711937.965126, relative gap 1.5e-15.

## Results

| size | route | peak GiB | held GiB | total s | write s | read s (prepare / tables() / derived) | build s | vars | cons | nnz |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 37 × 168 | v2 | 0.38 | 0.38 | 2.1 | | | 2.1 | 160878 | 330894 | 633517 |
| 37 × 168 | flat | 0.60 | 0.60 | 25.4 | 6.4 | 17.7 (1.4 / 14.5 / 1.6) | 1.3 | 154661 | 299444 | 610467 |
| 37 × 8760 | v2 | 3.08 | 2.41 | 7.5 (7.2–7.9) | | | 7.5 (7.2–7.9) | 8366238 | 17231358 | 33096285 |
| 37 × 8760 | flat | 8.57 | 5.94 | 43.2 | 6.5 (6.4–6.8) | 17.8 (1.4 / 14.7 / 1.6) | 18.8 (18.0–19.3) | 8042117 | 15610388 | 31913315 |
| 128 × 8760 | v2 | 9.75 | 5.99 | 23.1 (22.3–23.4) | | | 23.1 (22.3–23.4) | 28927031 | 59543231 | 114322422 |
| 128 × 8760 | flat | killed at 11.1 | | | 6.5 | 17.9 (1.3 / 14.9 / 1.5) | killed | | | |
| 512 × 2190 | v2 | 9.76 | 5.97 | 30.3 (25.4–31.1) | | | 30.3 (25.4–31.1) | 28935943 | 59549953 | 114257140 |
| 512 × 2190 | flat | killed at 11.0 | | | 7.5 | 20.5 (1.4 / 17.1 / 1.9) | killed | | | |
| 512 × 8760 | v2 | killed at 11.0 | | | | | killed | | | |
| 512 × 8760 | flat | killed at 11.1 | | | 10.6 | 31.6 (1.7 / 27.8 / 2.0) | killed | | | |

Killed runs ran once. Every flat kill happened in `Model.from_spec`; the phases before it finished
(peak of the read phase: 1.9, 2.0 and 6.5 GiB). The v2 kill at 512 × 8760 happened in `create_model`.

| size | peak flat/v2 | held flat/v2 | time flat/v2 | build-only flat/v2 | vars flat/v2 | cons flat/v2 | nnz flat/v2 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 37 × 168 | 1.58 | 1.58 | 12.1 | 0.62 | 0.961 | 0.905 | 0.964 |
| 37 × 8760 | 2.78 | 2.46 | 5.76 | 2.51 | 0.961 | 0.906 | 0.964 |

The flat model is smaller. Per snapshot it has 37 fewer variables: the Load `power` adds 37, and
storage has one `store_power` for 74 entities where v2 has `p_store` and `p_dispatch`/`p` for all 148.

## `tables()`: the fixed cost per query dominates

`tables()` issues 120 queries: 32 dimensions (about 3 ms each) and 88 parameters and relations
(mean 0.16 s, median 0.065 s). `breakpoint` alone takes 1.9 s, though the proxy has no curves: it runs
one aggregate per curve parameter. Reading `flags()` and the entries adds 0.6 s. The derived tables
issue 40 DuckDB queries in 1.6 s.

| size | Arrow MiB | `tables()` s | derived s |
|---|---:|---:|---:|
| 37 × 168 | 7 | 13.5 | 1.6 |
| 37 × 8760 | 373 | 13.7 | 1.6 |
| 128 × 8760 | 1303 | 14.9 | 1.7 |
| 512 × 2190 | 1326 | 17.4 | 2.0 |
| 512 × 8760 | about 5300 (estimated) | 27.8 | 2.0 |

From 7 MiB to 1.3 GiB of data, the time grows by 1.4 s. So the fixed cost dominates at 37 and 128
nodes and at 512 × 2190. Only at 512 × 8760 does data volume reach about half of the time.
The fixed cost is about 0.14 s per parameter query (12 s over 87), 14 times the 10 ms found
earlier. It comes from the `WorkingRecord`: in a separate bench, five parameter queries take
0.33 s each on it and 0.03 s each on the plain record read back from its URI (37 × 168, one run). For one query, planning the relation in
Python took 0.7 s and running it 0.2 s.

## Static data repeated per snapshot

Six tables repeat static values once per snapshot. At 128 × 8760 they hold 25.9 million rows
(1060 of 1303 MiB, 81 %) for 2956 distinct values:
`efficiency` 12666960 rows (1446 distinct), `marginal_cost` 6727680 (768),
`efficiency_dispatch` and `efficiency_store` 2242560 each (256), `s_max_pu` 1681920 (192),
`p_min_pu` 332880 (38). They cost data volume, but little time (the point above).

## Anomalies

1. `Model.from_spec` keeps the named expressions on the model (`expressions=True` by default):
   2.9 GiB of the 5.9 GiB held at 37 × 8760 (`injection`, `arrival`, `connection_power`,
   `linear_arrival` about 0.23 GiB each). With `expressions=False`: peak 6.1, held 3.6 GiB (one run).
2. Variables and constraints are allocated dense over all entities, even where masked:
   `curve_delivery`, `curve_primary` and `curve_running_cost` have no active rows but take
   141 MiB at 37 × 2190. Variables plus constraints take 2.1 GiB on the flat side at 37 × 8760.
   For v2 they take 0.35 GiB at 37 × 2190, against 0.54 GiB for flat.
3. Default HiGHS simplex is slow on both LPs (37 × 24: 14 s each); the parity check uses IPM.

## Changes

- `measure.py`: non-zeros per model; split of the flat read phase; route `profile` (per-query
  times, rows, bytes, distinct rows, derived query count); `--check` (parity solve);
  `--timeout-s` (default 1800, records `status: "timeout"`); summary with spread; ruff-formatted.
  The old flat path ran unchanged; it had no bug.
- No change to `proxy.py` or to code in `repos/`.
- `measure_final.jsonl`: all runs above, plus one `profile` row per size.
