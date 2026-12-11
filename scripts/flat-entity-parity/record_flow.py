"""Trace and time each hop of the flat route from a network to Arrow tables.

The route: ``n.to_datarecord()`` -> ``Workspace.write`` -> ``WorkingRecord`` ->
``as_one_scenario`` (write phase), then ``contract`` -> ``sources`` (read
phase: ``prepare``, datarecord ``tables()``, PyPSA's derived tables). It stops
before ``Model.from_spec``.

Each hop is one or more functions wrapped by monkeypatching in this process
only; a hop's time is exclusive of the hops called inside it. ``--mode time``
runs the route once per fresh process; the driver takes the median of 3.
``--mode duck`` counts DuckDB 2.0's ``_seam.bind`` (each derived relation is
bound once) and ``_seam.submit`` (each statement run) per hop. ``--mode query``
plans and runs single parameter queries on the ``WorkingRecord`` and on the
same data written back as a plain record, with DuckDB's own profiling;
``--mode tables`` times the whole ``tables()`` on both.
"""

from __future__ import annotations

import argparse
import functools
import inspect
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import warnings
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SIZES = ((37, 168), (37, 8760))
QUERIES = ("marginal_cost", "p_max_pu", "efficiency")

PHASE = ["write"]
STACK: list[list[Any]] = []
EXCL: dict[str, float] = defaultdict(float)
RUNS: dict[str, int] = defaultdict(int)
DUCK: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
META: dict[str, Any] = {}
WHERE: dict[str, str] = {}


def emit(record: dict[str, Any]) -> None:
    print(json.dumps(record), flush=True)


def where_of(func: Callable[..., Any]) -> str:
    func = inspect.unwrap(func)
    path = Path(inspect.getsourcefile(func)).resolve()
    line = inspect.getsourcelines(func)[1]
    try:
        return f"{path.relative_to(ROOT)}:{line}"
    except ValueError:
        return f"{path}:{line}"


def enter(hop: str, count: bool = True) -> None:
    STACK.append([hop, time.perf_counter(), 0.0, count])


def leave() -> None:
    hop, start, inner, count = STACK.pop()
    elapsed = time.perf_counter() - start
    EXCL[hop] += elapsed - inner
    RUNS[hop] += int(count)
    if STACK:
        STACK[-1][2] += elapsed


def timed(
    hop: str | Callable[[], str], func: Callable[..., Any], count: bool = True
) -> Callable[..., Any]:
    @functools.wraps(func)
    def inner(*args: Any, **kwargs: Any) -> Any:
        name = hop() if callable(hop) else hop
        enter(name, count and name == getattr(hop, "key", name))
        try:
            return func(*args, **kwargs)
        finally:
            leave()

    return inner


def patch(
    owner: Any, name: str, hop: str | Callable[[], str], count: bool = True
) -> None:
    raw = inspect.getattr_static(owner, name)
    key = hop if isinstance(hop, str) else getattr(hop, "key", name)
    if isinstance(raw, classmethod):
        if count:
            WHERE.setdefault(key, where_of(raw.__func__))
        setattr(owner, name, classmethod(timed(hop, raw.__func__, count)))
        return
    func = getattr(owner, name)
    if count:
        WHERE.setdefault(key, where_of(func))
    setattr(owner, name, timed(hop, func, count))


def phased(write: str, read: str) -> Callable[[], str]:
    def pick() -> str:
        return write if PHASE[0] == "write" else read

    return pick


def absorbed(default: str) -> Callable[[], str]:
    def pick() -> str:
        for frame in reversed(STACK):
            if frame[0] in OWNERS:
                return frame[0]
        return default

    pick.key = default
    return pick


OWNERS = {
    "prepare",
    "derived",
    "one_scenario",
    "contract",
    "store_write",
    "source_relations",
    "write_layer_rest",
    "working_init",
    "working_fill_axes",
    "refuse_unheld",
    "refuse_unordered",
    "owner_map_rows",
    "open_record",
    "widened",
    "to_datarecord",
}


def instrument() -> None:
    import datarecord.resolve.record as resolve_record
    import datarecord.tools.mathspec as dmath
    import mathspec
    import pypsa
    import pypsa.optimization.flat as flat_pkg
    from datarecord import mutable, templates
    from datarecord.resolve.axes import Axes
    from datarecord.schema.schema import Schema
    from datarecord.store import store, write
    from datarecord.store.manifest import Manifest
    from pypsa.optimization.flat import build, record

    patch(pypsa.Network, "to_datarecord", "to_datarecord")
    WHERE["to_spec"] = where_of(mathspec.to_spec)
    mathspec.to_spec = timed(phased("to_spec", "contract"), mathspec.to_spec)
    patch(record, "widened", "widened")
    patch(build, "working_record", "store_write")
    patch(store.Workspace, "write", "store_write", False)
    patch(store, "layer_data", "store_write", False)
    patch(write._RecordLikeAsLayerData, "axis", "source_relations")
    patch(write._RecordLikeAsLayerData, "attribute", "source_relations")
    patch(write, "_validate_frame", "validate")
    patch(Schema, "require_takes", "validate", False)
    patch(Schema, "refuse_partial_tuples", "validate", False)
    patch(write, "cast_declared", "validate", False)
    patch(write, "refuse_one_of_file", "validate", False)
    patch(write, "_write_frame", "write_parquet")
    patch(store, "write_layer", "write_layer_rest")
    patch(write, "refuse_twice", "refuse_twice_axes")
    patch(write, "refuse_unheld", "refuse_unheld")
    patch(write, "_refuse_unordered", "refuse_unordered")
    patch(write, "_require_living_references", "living_references")
    patch(write, "stored_owner_map_rows", "owner_map_rows")
    write.write_parquet = timed(
        lambda: (
            "owner_map_rows"
            if STACK and STACK[-1][0] in ("write_layer_rest", "owner_map_rows")
            else "write_parquet"
        ),
        write.write_parquet,
        False,
    )
    patch(Axes, "resolve", phased("fold_axes", "fold_axes_read"))
    patch(Manifest, "write", "open_record", False)
    patch(store.Workspace, "at", "open_record")
    patch(mutable.WorkingRecord, "__init__", "working_init")
    patch(mutable.WorkingRecord, "_fill", "working_fill_axes")
    patch(mutable, "create_table", "working_tables")
    patch(resolve_record, "_owners", phased("working_owners", "read_owners"))
    patch(record, "contract", "contract")
    flat_pkg.contract = record.contract
    patch(record, "fragment", "contract", False)
    patch(record, "as_subsets", "prepare")
    patch(record, "as_members", "prepare", False)
    patch(record, "as_one_scenario", phased("one_scenario", "prepare"))
    for name in (
        "committed",
        "cycles",
        "as_cycles",
        "delays",
        "positions",
        "windows",
        "maintenance_windows",
        "limits",
        "switched",
        "curve_values",
    ):
        patch(record, name, "derived", name == "curve_values")
    patch(resolve_record.Record, "flags", absorbed("tables_flags"))
    patch(dmath, "_entries", "tables_flags", False)
    patch(dmath, "_positions", "tables_breakpoint", False)
    patch(dmath, "_labels", "tables_dims", False)
    patch(dmath, "_table", "param_plan_rest")
    patch(resolve_record.Record, "_relation", absorbed("param_plan_attribute"))
    patch(resolve_record.Record, "_axis_frame", absorbed("param_plan_axes"))
    patch(resolve_record.Record, "_property_frame", absorbed("param_plan_axes"))
    patch(dmath, "settle", absorbed("param_plan_settle"))
    patch(resolve_record, "_table", absorbed("param_plan_ownermap"))
    patch(resolve_record, "owned_rows", absorbed("param_plan_layers"))
    patch(templates.Templated, "bind", absorbed("param_plan_template"))
    record.settle = dmath.settle
    WHERE["param_run"] = where_of(dmath.tables)
    WHERE["tables_dims"] = where_of(dmath._labels)
    WHERE["tables_breakpoint"] = where_of(dmath._positions)
    record.tables = traced_tables


def traced_tables(record: Any, program: Any) -> dict[str, Any]:
    from datarecord.tools import mathspec as dmath

    schema = record.schema
    read = {*program.relations, *program.parameters} - set(program.dimensions)
    entries = dmath._entries(schema, read)
    flags = record.flags()
    out: dict[str, Any] = {}
    for name in program.dimensions:
        if name in schema.dimensions:
            rel = dmath._labels(record, name)
            enter("tables_dims", True)
            out[name] = rel.to_arrow_table()
            leave()
    if dmath.BREAKPOINT in program.dimensions:
        rel = dmath._positions(record, entries, program)
        enter("tables_breakpoint", True)
        out[dmath.BREAKPOINT] = rel.to_arrow_table()
        leave()
    for name in (*program.relations, *program.parameters):
        if name in entries:
            rel = dmath._table(record, name, entries[name], flags)
            enter("param_run")
            out[name] = rel.to_arrow_table()
            leave()
    META["tables_out"] = {
        "tables": len(out),
        "rows": sum(t.num_rows for t in out.values()),
        "bytes": sum(t.nbytes for t in out.values()),
    }
    return out


def tally(kind: str, start: float) -> None:
    hop = STACK[-1][0] if STACK else "outside"
    DUCK[hop][f"{kind}_n"] += 1
    DUCK[hop][f"{kind}_s"] += time.perf_counter() - start


SEAM = """
def bind(con, sql, capture=False, values=None):
    start = perf_counter()
    try:
        if capture:
            names, types, parameters, return_type, deferred, captured, writes = con._bind(
                sql, capture=True, with_writes=True, values=values
            )
            return Signature(names, types, parameters, return_type, deferred, captured, writes)
        names, types, parameters, return_type, deferred, writes = con._bind(
            sql, with_writes=True, values=values
        )
        return Signature(names, types, parameters, return_type, deferred, (), writes)
    finally:
        tally("bind", start)


def submit(con, sql, values, format="rows", batch_size=DEFAULT_BATCH_SIZE):
    start = perf_counter()
    try:
        return con._submit(sql, values, format, batch_size)
    finally:
        tally("submit", start)
"""


def count_duckdb() -> None:
    from duckdb import _seam

    space = {
        "__name__": _seam.__name__,
        "perf_counter": time.perf_counter,
        "tally": tally,
        "Signature": _seam.Signature,
        "DEFAULT_BATCH_SIZE": _seam.DEFAULT_BATCH_SIZE,
    }
    exec(compile(SEAM, _seam.__file__, "exec"), space)
    _seam.bind = space["bind"]
    _seam.submit = space["submit"]


def network_bytes(n: Any) -> dict[str, int]:
    static = sum(int(c.static.memory_usage(deep=True).sum()) for c in n.components)
    dynamic = 0
    frames = 0
    for c in n.components:
        for frame in c.dynamic.values():
            if frame.size:
                dynamic += int(frame.memory_usage(deep=True).sum())
                frames += 1
    return {"static_bytes": static, "dynamic_bytes": dynamic, "dynamic_frames": frames}


def files_written(base: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for kind in ("dimensions", "attributes"):
        files = list((base / kind).glob("*.parquet"))
        out[kind] = {"files": len(files), "bytes": sum(f.stat().st_size for f in files)}
    rest = [f for f in base.glob("*") if f.is_file()]
    out["root"] = {f.name: f.stat().st_size for f in rest}
    return out


def route(nodes: int, snapshots: int, mode: str) -> None:
    warnings.filterwarnings("ignore")
    sys.path.insert(0, str(HERE))
    import logging

    logging.disable(logging.WARNING)
    from proxy import proxy

    n = proxy(nodes, snapshots, seed=0)
    META["network"] = network_bytes(n)
    import pypsa.optimization.flat as flat_pkg
    from pypsa.optimization.flat import record

    instrument()
    if mode == "duck":
        count_duckdb()
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        PHASE[0] = "write"
        start = time.perf_counter()
        rec = flat_pkg.open_network(n, str(Path(tmp) / "record"))
        record.as_one_scenario(rec)
        write_s = time.perf_counter() - start
        PHASE[0] = "read"
        start = time.perf_counter()
        spec = record.contract(rec.schema)
        read = record.sources(rec, spec)
        read_s = time.perf_counter() - start
        META["files"] = files_written(Path(tmp) / "record")
        derived = {k: v for k, v in read.items() if k not in spec.program.dimensions}
        META["sources_out"] = {
            "tables": sum(1 for v in read.values() if hasattr(v, "nbytes")),
            "bytes": sum(v.nbytes for v in read.values() if hasattr(v, "nbytes")),
        }
        del derived
        tables = rec.con.sql(
            "SELECT count(*) FROM duckdb_tables() WHERE schema_name NOT IN ('main')"
        ).fetchall()[0][0]
        META["staging_tables"] = int(tables)
    emit(
        {
            "mode": mode,
            "nodes": nodes,
            "snapshots": snapshots,
            "write_s": write_s,
            "read_s": read_s,
            "hops": dict(EXCL),
            "runs": dict(RUNS),
            "duck": {k: dict(v) for k, v in DUCK.items()},
            "where": WHERE,
            "meta": META,
        }
    )


def operators(node: dict[str, Any]) -> int:
    return 1 + sum(operators(c) for c in node.get("children", []))


def profiled(con: Any, rel: Any, path: str) -> dict[str, Any]:
    con.execute("PRAGMA enable_profiling='json'")
    con.execute("PRAGMA profiling_mode='detailed'")
    con.execute(f"SET profiling_output='{path}'")
    start = time.perf_counter()
    table = rel.to_arrow_table()
    run = time.perf_counter() - start
    con.execute("PRAGMA disable_profiling")
    prof = json.loads(Path(path).read_text())
    timing = sum(_timing(c) for c in prof["operator"])
    top = sorted(
        ((v, k) for k, v in prof["optimizer"].items() if k != "total_time"),
        reverse=True,
    )[:3]
    return {
        "run_s": run,
        "rows": table.num_rows,
        "bind_s": prof["planner"]["binding_time"],
        "planner_s": prof["planner"]["total_time"],
        "optimizer_s": prof["optimizer"]["total_time"],
        "physical_s": prof["physical_planner"]["total_time"],
        "operators_s": timing,
        "query_s": prof["query"]["total_time"],
        "operators": sum(operators(c) for c in prof["operator"]),
        "top_optimizers": {k: round(v, 4) for v, k in top},
    }


def _timing(node: dict[str, Any]) -> float:
    return node.get("timing", 0.0) + sum(_timing(c) for c in node.get("children", []))


def query(nodes: int, snapshots: int) -> None:
    warnings.filterwarnings("ignore")
    sys.path.insert(0, str(HERE))
    import logging

    logging.disable(logging.WARNING)
    from datarecord import Workspace
    from datarecord.tools.mathspec import _entries, _table
    from proxy import proxy
    from pypsa.optimization.flat import contract, open_network
    from pypsa.optimization.flat.record import as_members, as_one_scenario, as_subsets

    n = proxy(nodes, snapshots, seed=0)
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        working = open_network(n, f"{tmp}/record")
        spec = contract(working.schema)
        for stage in (as_one_scenario, as_subsets, as_members):
            stage(working)
        start = time.perf_counter()
        plain = Workspace.process().write(working, f"{tmp}/plain")
        rewrite_s = time.perf_counter() - start
        program = spec.program
        names = {*program.relations, *program.parameters} - set(program.dimensions)
        entries = _entries(working.schema, names)
        out: dict[str, Any] = {"rewrite_s": rewrite_s, "records": {}}
        for label, rec in (("working", working), ("plain", plain)):
            start = time.perf_counter()
            flags = rec.flags()
            rows: dict[str, Any] = {"flags_s": time.perf_counter() - start}
            for name in QUERIES:
                start = time.perf_counter()
                rel = _table(rec, name, entries[name], flags)
                plan = time.perf_counter() - start
                sql = rel.sql_query()
                prof = profiled(rec.con, rel, f"{tmp}/{label}_{name}.json")
                rows[name] = {
                    "plan_py_s": plan,
                    "sql_chars": len(sql),
                    "selects": sql.upper().count("SELECT"),
                    "joins": sql.upper().count(" JOIN "),
                    "anti_joins": sql.upper().count("ANTI JOIN"),
                    "unions": sql.upper().count("UNION"),
                    **prof,
                }
            start = time.perf_counter()
            single = rec.attributes["marginal_cost"]
            rows["attribute_plan_s"] = time.perf_counter() - start
            rows["attribute_sql_chars"] = len(single.sql_query())
            rows["owner_map_sql_chars"] = len(
                rec._owners_of("marginal_cost").sql_query()
            )
            rows["axis_sql_chars"] = {
                d: len(rec.dimensions[d].sql_query())
                for d in rec.schema.dimensions_of("marginal_cost")
            }
            out["records"][label] = rows
        count = working.con.sql(
            "SELECT schema_name LIKE '%' AS any, count(*) FROM duckdb_tables() "
            "WHERE database_name = 'datarecord' GROUP BY ALL"
        ).fetchall()
        out["catalog_tables"] = count
    emit({"mode": "query", "nodes": nodes, "snapshots": snapshots, **out})


def whole_tables(nodes: int, snapshots: int) -> None:
    warnings.filterwarnings("ignore")
    sys.path.insert(0, str(HERE))
    import logging

    logging.disable(logging.WARNING)
    from datarecord import Workspace
    from datarecord.tools.mathspec import tables
    from proxy import proxy
    from pypsa.optimization.flat import contract, open_network
    from pypsa.optimization.flat.record import as_members, as_one_scenario, as_subsets

    n = proxy(nodes, snapshots, seed=0)
    out: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        working = open_network(n, f"{tmp}/record")
        spec = contract(working.schema)
        for stage in (as_one_scenario, as_subsets, as_members):
            stage(working)
        plain = Workspace.process().write(working, f"{tmp}/plain")
        for label, rec in (("working", working), ("plain", plain)):
            start = time.perf_counter()
            read = tables(rec, spec.program)
            out[f"{label}_s"] = time.perf_counter() - start
            out[f"{label}_rows"] = sum(t.num_rows for t in read.values())
    emit({"mode": "tables", "nodes": nodes, "snapshots": snapshots, **out})


def driver(args: argparse.Namespace) -> None:
    log = Path(args.log)
    for nodes, snapshots in SIZES:
        jobs = [("time", 0)] * args.repeat + [("duck", 0), ("query", 0), ("tables", 0)]
        for mode, _ in jobs:
            start = time.perf_counter()
            out = subprocess.run(
                [
                    sys.executable,
                    __file__,
                    "--child",
                    mode,
                    "--nodes",
                    str(nodes),
                    "--snapshots",
                    str(snapshots),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            rows = [x for x in out.stdout.splitlines() if x.startswith("{")]
            with log.open("a") as f:
                for row in rows:
                    f.write(row + "\n")
            print(
                f"{nodes}x{snapshots} {mode} rc={out.returncode} "
                f"{time.perf_counter() - start:.1f}s rows={len(rows)}",
                flush=True,
            )
            if out.returncode:
                print(out.stderr[-2000:], flush=True)


HOPS: list[dict[str, Any]] = [
    {
        "id": "to_datarecord",
        "phase": "write",
        "label": "wrap network as record",
        "package": "pypsa",
        "in": "pypsa.Network (pandas static + dynamic frames)",
        "out": "lazy RecordLike: schema + LazyRelations, nothing read yet",
    },
    {
        "id": "to_spec",
        "phase": "write",
        "label": "parse flat spec",
        "package": "mathspec",
        "in": "flat.yaml",
        "out": "mathspec Spec / Program",
    },
    {
        "id": "widened",
        "phase": "write",
        "label": "widen schema with spec",
        "package": "datarecord",
        "in": "lazy record + Program",
        "out": "_Widened record: schema plus result attributes and spec dims",
    },
    {
        "id": "source_relations",
        "phase": "write",
        "label": "build source DuckDB relations",
        "package": "pypsa",
        "in": "pandas frames per component and attribute",
        "out": "one unexecuted DuckDB relation per axis/attribute (Arrow list arrays registered via from_arrow/from_df)",
    },
    {
        "id": "validate",
        "phase": "write",
        "label": "check shapes and types",
        "package": "datarecord",
        "in": "relation (columns and types only) + written file",
        "out": "nothing (raises on mismatch); cast relation",
    },
    {
        "id": "write_parquet",
        "phase": "write",
        "label": "execute and write Parquet",
        "package": "datarecord",
        "in": "relation: pandas/Arrow -> unnest + cross join with snapshot labels",
        "out": "dimensions/*.parquet and attributes/*.parquet on disk",
    },
    {
        "id": "write_layer_rest",
        "phase": "write",
        "label": "read files back",
        "package": "datarecord",
        "in": "Parquet file URI",
        "out": "read_parquet relation per file, plus loop overhead",
    },
    {
        "id": "refuse_twice_axes",
        "phase": "write",
        "label": "check duplicate labels/rows",
        "package": "datarecord",
        "in": "Parquet relation per axis and per attribute",
        "out": "nothing (raises on a duplicate)",
    },
    {
        "id": "fold_axes",
        "phase": "write",
        "label": "fold written axes",
        "package": "datarecord",
        "in": "dimensions/*.parquet",
        "out": "Axes: folded label relations + dead labels",
    },
    {
        "id": "refuse_unordered",
        "phase": "write",
        "label": "check broadcast ambiguity",
        "package": "datarecord",
        "in": "attribute Parquet relation",
        "out": "nothing; one query per pair of NULL patterns",
    },
    {
        "id": "refuse_unheld",
        "phase": "write",
        "label": "check labels exist",
        "package": "datarecord",
        "in": "attribute Parquet relation + folded axes",
        "out": "nothing; one anti-join query per attribute",
    },
    {
        "id": "living_references",
        "phase": "write",
        "label": "check references live",
        "package": "datarecord",
        "in": "axes + property relations",
        "out": "nothing",
    },
    {
        "id": "owner_map_rows",
        "phase": "write",
        "label": "write owner map",
        "package": "datarecord",
        "in": "every attribute Parquet file",
        "out": "owner_map_rows.parquet (who holds which coordinate)",
    },
    {
        "id": "open_record",
        "phase": "write",
        "label": "write manifest, open record",
        "package": "datarecord",
        "in": "LayerFiles + schema",
        "out": "manifest.json; Record over DirectorySource (shared fold tables in DuckDB)",
    },
    {
        "id": "store_write",
        "phase": "write",
        "label": "write loop overhead",
        "package": "datarecord",
        "in": "-",
        "out": "-",
    },
    {
        "id": "working_tables",
        "phase": "write",
        "label": "create staging tables",
        "package": "datarecord",
        "in": "schema",
        "out": "empty DuckDB staging tables per axis and attribute",
    },
    {
        "id": "working_fill_axes",
        "phase": "write",
        "label": "copy axes to staging",
        "package": "datarecord",
        "in": "folded axes of the Record",
        "out": "staged axis tables (rows copied)",
    },
    {
        "id": "working_owners",
        "phase": "write",
        "label": "read frozen owner map",
        "package": "datarecord",
        "in": "owner map of the frozen layer",
        "out": "per-attribute owners dict",
    },
    {
        "id": "working_init",
        "phase": "write",
        "label": "staging setup rest",
        "package": "datarecord",
        "in": "Record",
        "out": "WorkingRecord (DirectorySource + StagedSource); owner staging tables per attribute",
    },
    {
        "id": "one_scenario",
        "phase": "write",
        "label": "stage base scenario",
        "package": "pypsa",
        "in": "WorkingRecord",
        "out": "staged scenario label + scenario_weight row",
    },
    {
        "id": "contract",
        "phase": "read",
        "label": "merge record into spec",
        "package": "pypsa",
        "in": "schema + flat.yaml",
        "out": "merged Spec (fragment + spec)",
    },
    {
        "id": "prepare",
        "phase": "read",
        "label": "stage subsets and groups",
        "package": "pypsa",
        "in": "WorkingRecord",
        "out": "staged subset axes and entity properties",
    },
    {
        "id": "tables_flags",
        "phase": "read",
        "label": "fold flags and entries",
        "package": "datarecord",
        "in": "WorkingRecord owner map (folded above frozen layer)",
        "out": "Flags per attribute; entry list",
    },
    {
        "id": "fold_axes_read",
        "phase": "read",
        "label": "fold axes with staging",
        "package": "datarecord",
        "in": "frozen axes + staged axis tables",
        "out": "Axes relations",
    },
    {
        "id": "read_owners",
        "phase": "read",
        "label": "fold owner map",
        "package": "datarecord",
        "in": "owner map",
        "out": "owners per attribute",
    },
    {
        "id": "tables_dims",
        "phase": "read",
        "label": "read dimension labels",
        "package": "datarecord",
        "in": "folded axis relation",
        "out": "Arrow table per dimension",
    },
    {
        "id": "tables_breakpoint",
        "phase": "read",
        "label": "count curve breakpoints",
        "package": "datarecord",
        "in": "curve attributes",
        "out": "Arrow range table",
    },
    {
        "id": "param_plan_attribute",
        "phase": "read",
        "label": "plan attribute fold",
        "package": "datarecord",
        "in": "Parquet layer rows + staged table + owner-map fold",
        "out": "folded long relation (unexecuted)",
    },
    {
        "id": "param_plan_layers",
        "phase": "read",
        "label": "plan layer rows",
        "package": "datarecord",
        "in": "attributes/<name>.parquet + staged attribute table",
        "out": "one relation per owning layer (unexecuted)",
    },
    {
        "id": "param_plan_ownermap",
        "phase": "read",
        "label": "plan owner-map fold",
        "package": "datarecord",
        "in": "frozen owner_map table + staged owner tables + restated axes",
        "out": "owner-map relation of one attribute (unexecuted)",
    },
    {
        "id": "param_plan_template",
        "phase": "read",
        "label": "bind read template",
        "package": "datarecord",
        "in": "ReadPlan template + slots (values, owner map, dead labels)",
        "out": "folded long relation (unexecuted)",
    },
    {
        "id": "param_plan_axes",
        "phase": "read",
        "label": "plan axis relations",
        "package": "datarecord",
        "in": "folded axes",
        "out": "axis / property relation (unexecuted)",
    },
    {
        "id": "param_plan_settle",
        "phase": "read",
        "label": "plan broadcast settle",
        "package": "datarecord",
        "in": "long relation + axes + flags",
        "out": "settled relation over dims (unexecuted)",
    },
    {
        "id": "param_plan_rest",
        "phase": "read",
        "label": "plan projection and filters",
        "package": "datarecord",
        "in": "settled relation",
        "out": "relation: flat dims + typed value",
    },
    {
        "id": "param_run",
        "phase": "read",
        "label": "optimise and run query",
        "package": "datarecord",
        "in": "relation (SQL of ~26 kB, ~270 operators)",
        "out": "Arrow table per parameter/relation",
    },
    {
        "id": "derived",
        "phase": "read",
        "label": "build route-derived tables",
        "package": "pypsa",
        "in": "Arrow tables + WorkingRecord",
        "out": "extra Arrow tables via DuckDB/pyarrow",
    },
]


def summarise(args: argparse.Namespace) -> None:
    rows = [json.loads(x) for x in Path(args.log).read_text().splitlines() if x.strip()]
    time_rows = {
        s: [r for r in rows if r["mode"] == "time" and r["snapshots"] == s]
        for _, s in SIZES
    }
    duck_rows = {r["snapshots"]: r for r in rows if r["mode"] == "duck"}
    query_rows = {r["snapshots"]: r for r in rows if r["mode"] == "query"}
    table_rows = {r["snapshots"]: r for r in rows if r["mode"] == "tables"}
    med = {
        s: {
            "write": statistics.median(r["write_s"] for r in rs),
            "read": statistics.median(r["read_s"] for r in rs),
            "hops": {
                h: statistics.median(r["hops"].get(h, 0.0) for r in rs)
                for h in {k for r in rs for k in r["hops"]}
            },
        }
        for s, rs in time_rows.items()
    }
    known = {h["id"] for h in HOPS}
    stray = {h for s in med for h in med[s]["hops"]} - known
    if stray:
        raise ValueError(f"hops without a description: {stray}")
    where = time_rows[8760][0]["where"]
    notes = json.loads(Path(args.notes).read_text())
    out_hops = []
    for hop in HOPS:
        h = hop["id"]
        s168 = med[168]["hops"].get(h, 0.0)
        s8760 = med[8760]["hops"].get(h, 0.0)
        runs = time_rows[8760][0]["runs"].get(h, 0)
        if not runs and not s168:
            continue
        note = notes.get(h, {})
        duck = {s: duck_rows[s]["duck"].get(h, {}) for s in duck_rows}
        out_hops.append(
            {
                "id": h,
                "phase": hop["phase"],
                "label": hop["label"],
                "package": hop["package"],
                "where": note.get("where", where.get(h, "")),
                "in": note.get("in", hop["in"]),
                "out": note.get("out", hop["out"]),
                "runs": note.get("runs", runs),
                "s_168": round(s168, 3),
                "s_8760": round(s8760, 3),
                "duckdb_calls_8760": {
                    k: round(v, 3) if k.endswith("_s") else int(v)
                    for k, v in duck.get(8760, {}).items()
                },
                "why_slow": note.get("why_slow"),
                "evidence": note.get("evidence", "measured"),
                "fix": note.get("fix"),
            }
        )
    totals = {}
    unaccounted = {}
    for phase in ("write", "read"):
        totals[phase] = {}
        unaccounted[phase] = {}
        for s in med:
            total = med[s][phase]
            summed = sum(
                v
                for h, v in med[s]["hops"].items()
                if next(x for x in HOPS if x["id"] == h)["phase"] == phase
            )
            totals[phase][f"s_{s}"] = round(total, 3)
            unaccounted[phase][f"s_{s}"] = round(total - summed, 3)
    result = {
        "route": "flat: n.to_datarecord() -> Workspace.write -> WorkingRecord -> contract/sources -> Arrow tables (stops before Model.from_spec)",
        "network": "proxy(37, snapshots, seed=0)",
        "method": "exclusive wall time per hop, monkeypatched wrappers, median of 3 fresh processes per size; DuckDB bind/submit counts from one extra run per size with duckdb._seam.bind/submit replaced by timed copies",
        "hops": out_hops,
        "totals": totals,
        "unaccounted": unaccounted,
        "meta": {s: time_rows[s][0]["meta"] for s in time_rows},
        "query_bench": {s: query_rows[s] for s in query_rows},
        "tables_bench": {s: table_rows[s] for s in table_rows},
    }
    Path(args.out).write_text(json.dumps(result, indent=1) + "\n")
    for hop in out_hops:
        print(
            f"{hop['phase']:5} {hop['id']:22} runs={hop['runs']:4} {hop['s_168']:7.3f} {hop['s_8760']:7.3f}"
        )
    print("totals", totals, "unaccounted", unaccounted)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--child", choices=("time", "duck", "query", "tables"))
    parser.add_argument("--nodes", type=int, default=37)
    parser.add_argument("--snapshots", type=int, default=168)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--log", default=str(HERE / "results" / "record_flow.jsonl"))
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--notes", default=str(HERE / "record_flow_notes.json"))
    parser.add_argument("--out", default=str(HERE / "results" / "record_flow.json"))
    args = parser.parse_args()
    if args.child == "query":
        query(args.nodes, args.snapshots)
    elif args.child == "tables":
        whole_tables(args.nodes, args.snapshots)
    elif args.child:
        route(args.nodes, args.snapshots, args.child)
    elif args.summary:
        summarise(args)
    else:
        driver(args)


if __name__ == "__main__":
    main()
