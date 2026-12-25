"""Impala: what the caller may see of the databases and tables, and one read-only statement at a time."""
from __future__ import annotations

import datetime
import json

from ..auth.context import current_session, require_user
from ..policies import Query
from ..sql import guard, not_in
from ..sql.guard import check_identifier, check_read_only
from .toolbox import clamp, run

SECTIONS = {"partition information": "partitions", "detailed table information": "info", "storage information": "storage"}
LONGEST_PROPERTY = 200
MOST_DETAIL_ROWS = 500


def fit(result: dict, cell_chars: int, result_chars: int) -> dict:
    """Keep a result within what a client can take: cut values that are too long, then drop rows from the end.
    The result says what was done to it, so that nobody reads a cut value or a shortened list as the whole."""
    rows, cut = [], 0
    for row in result.get("rows") or []:
        fitted = []
        for value in row:
            if isinstance(value, str) and len(value) > cell_chars:
                value, cut = value[:cell_chars] + f"... ({len(value)} characters)", cut + 1
            fitted.append(value)
        rows.append(fitted)
    kept, size = len(rows), 0
    for index, row in enumerate(rows):
        size += len(json.dumps(row, ensure_ascii=False, default=str)) + 2
        if size > result_chars:
            kept = max(index, 1)   # a first row larger than the limit is still returned, its values already cut
            break
    if not cut and kept == len(rows):
        return result
    out = dict(result, rows=rows[:kept], row_count=kept)
    limited = {}
    if cut:
        limited["values_cut"] = cut
        limited["value_limit_chars"] = cell_chars
    if kept < len(rows):
        limited["rows_dropped"] = len(rows) - kept
        limited["result_limit_chars"] = result_chars
        out["truncated"] = True
    out["size_limited"] = limited
    return out


def records(result: dict, most: int = MOST_DETAIL_ROWS) -> list[dict]:
    """Rows as objects keyed by Impala's own column names: the columns differ by table format and Impala version."""
    return [dict(zip(result["columns"], row)) for row in result["rows"][:most]]


def _when(seconds) -> str | None:
    try:
        return datetime.datetime.fromtimestamp(float(seconds), datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _number(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def table_details(rows: list) -> dict:
    """What DESCRIBE FORMATTED says, as one object. Its rows are (name, type, comment) in sections that start with a
    "# ..." row; the table's properties are rows with an empty name under "Table Parameters:"."""
    section, columns, partition_columns, info, properties, storage = "columns", [], [], {}, {}, {}
    for row in rows:
        first, second, third = ((str(value).strip() if value is not None else "") for value in (list(row) + [None, None])[:3])
        if first.startswith("#"):
            section = SECTIONS.get(first.lstrip("# ").lower(), section if first.lstrip("# ").lower().startswith("col_name") else "other")
            continue
        if not first and not second:
            continue
        if section in ("columns", "partitions"):
            (columns if section == "columns" else partition_columns).append({"name": first, "type": second, "comment": third or None})
        elif section == "info":
            if first == "Table Parameters:":
                section = "properties"
            else:
                info[first.rstrip(":")] = second
        elif section == "properties" and not first:
            properties[second] = third
        elif section == "storage" and first:
            storage[first.rstrip(":")] = second
    iceberg = properties.get("table_type", "").upper() == "ICEBERG"
    snapshot_ms = _number(properties.get("current-snapshot-timestamp-ms"))
    return {
        "columns": columns,
        "partition_columns": partition_columns,
        "type": info.get("Table Type") or None,
        "iceberg": iceberg,
        "file_format": properties.get("write.format.default") if iceberg else (storage.get("InputFormat") or "").rsplit(".", 1)[-1] or None,
        "comment": properties.get("comment") or None,
        "owner": info.get("Owner") or None,
        "created": info.get("CreateTime") or None,
        "location": info.get("Location") or None,
        "rows": _number(properties.get("numRows")),            # as of the last COMPUTE STATS; -1 or missing when never computed
        "files": _number(properties.get("numFiles")),
        "size_bytes": _number(properties.get("totalSize")),
        "stats_computed_at": _when(properties.get("impala.lastComputeStatsTime")),
        "current_snapshot_at": _when(snapshot_ms / 1000) if snapshot_ms else None,
        "properties": {key: value for key, value in sorted(properties.items()) if len(value) <= LONGEST_PROPERTY},
    }


def register(box, impala, policies) -> None:
    settings = box.settings

    def sql(statement: str, limit: int) -> dict:
        return impala.run(require_user(), statement, limit)

    def guarded_sql(statement: str, limit: int) -> dict:
        """Run a user statement and release what the site's policies let the account see (see policies/).
        Only SELECT and WITH go through them: the other statements allowed here read no rows of a table."""
        user = require_user()
        if guard.kind(statement) not in guard.QUERIES:
            return impala.run(user, statement, limit)
        to_run = statement
        if settings.query_not_in_null_guard:
            # a NOT IN list with an empty value would leave no row at all: that list alone is run without its empty values
            to_run, _ = not_in.guard(statement, lambda probe: bool(impala.run(user, probe, 1)["rows"]))
        query = Query(user=user, statement=to_run, asked=statement, session=current_session.get())
        return policies.run(query, lambda statement_to_run: impala.run(user, statement_to_run, limit))

    @box.tool("List Impala databases", returns={"databases": "names of the databases the user may see"})
    async def impala_list_databases() -> dict:
        """List the Impala databases visible to the calling user."""
        result = await run(sql, "SHOW DATABASES", settings.query_max_limit)
        return {"databases": [row[0] for row in result["rows"]]}

    @box.tool("List Impala tables", arguments={
        "database": "the database to list; the configured one when empty",
    }, returns={
        "database": "the database that was listed",
        "tables": "names of its tables and views that the user may see"})
    async def impala_list_tables(database: str = "") -> dict:
        """List the tables in an Impala database that the calling user may see. Defaults to the configured database."""
        db = check_identifier(database or settings.impala_database, "database")
        result = await run(sql, f"SHOW TABLES IN `{db}`", settings.query_max_limit)
        return {"database": db, "tables": [row[0] for row in result["rows"]]}

    @box.tool("Describe an Impala table", arguments={
        "table": "the table's name",
        "database": "its database; the configured one when empty",
    }, returns={
        "database": "the database of the table",
        "table": "the table",
        "columns": "one object per column: name, type, comment"})
    async def impala_describe_table(table: str, database: str = "") -> dict:
        """Return column names, types and comments of an Impala table."""
        db = check_identifier(database or settings.impala_database, "database")
        name = check_identifier(table, "table")
        result = await run(sql, f"DESCRIBE `{db}`.`{name}`", settings.query_max_limit)
        columns = [{"name": r[0], "type": r[1], "comment": r[2] if len(r) > 2 else None} for r in result["rows"]]
        return {"database": db, "table": name, "columns": columns}

    @box.tool("Run a read-only Impala query", arguments={
        "query": "one SQL statement that reads: SELECT, WITH, SHOW, DESCRIBE or EXPLAIN",
        "limit": "the most rows to return; 0 for the server's default. The server caps it",
    }, returns={
        "columns": "column names, in order",
        "rows": "the rows, each a list of values in the order of `columns`",
        "row_count": "how many rows are in `rows`",
        "truncated": "true when there were more rows than were returned",
        "duration_ms": "how long Impala took, in milliseconds",
        "size_limited": "only when values or rows were cut to fit the size limits: values_cut and value_limit_chars, "
                        "rows_dropped and result_limit_chars",
        "notices": "only when a result policy acted: a list of {code, text}. The codes are listed under Notices and refusals",
        "notice": "the texts of `notices` as one string",
        "suppressed_rows": "only when a result policy left rows out: how many",
        "policy": "only when a result policy acted: what each policy did, in its own fields, and `executed_statement` "
                  "when the statement that ran is not the one that was asked for"})
    async def impala_execute_query(query: str, limit: int = 0) -> dict:
        """Run one read-only SQL statement (SELECT, WITH, SHOW, DESCRIBE, EXPLAIN) on Impala as the calling user.

        Ranger row filters and column masks for that user apply. Returns columns, rows, row_count and
        `truncated` (true when more rows existed than `limit`). `limit` defaults to the server setting.
        """
        statement = check_read_only(query)
        rows = clamp(limit or settings.query_default_limit, 1, settings.query_max_limit)
        result = await run(guarded_sql, statement, rows)
        return fit(result, settings.query_max_cell_chars, settings.query_max_result_chars)

    @box.tool("Explain an Impala query", arguments={"query": "a SELECT statement, or WITH ... SELECT"},
              returns={"plan": "Impala's plan as text, one line per step"})
    async def impala_explain_query(query: str) -> dict:
        """Return Impala's plan for a SELECT statement without running it.

        Use it to check a statement before running it (a wrong column or table name fails here, and costs nothing),
        and to see why a query is slow: which tables are scanned, how they are joined, and the memory estimate.
        """
        statement = check_read_only(query)
        if guard.kind(statement) not in guard.QUERIES:
            raise ValueError("give a SELECT statement (or WITH ... SELECT)")
        result = await run(sql, f"EXPLAIN {statement}", settings.query_max_limit)
        return {"plan": "\n".join(str(row[0]) for row in result["rows"])}

    @box.tool("Get details of an Impala table", arguments={
        "table": "the table's name",
        "database": "its database; the configured one when empty",
        "column_stats": "also return distinct values, nulls and sizes per column (from COMPUTE STATS; -1 means not computed)",
        "partitions": "also return the partitions with their rows and files (up to 500)",
        "history": "also return the snapshots of an Iceberg table: when the data was last changed",
    }, returns={
        "database": "the database of the table",
        "table": "the table",
        "columns": "one object per column: name, type, comment",
        "partition_columns": "the columns the table is partitioned by, in the same form",
        "type": "the table type as Impala reports it, for example MANAGED_TABLE or EXTERNAL_TABLE",
        "iceberg": "true for an Iceberg table",
        "file_format": "the file format, for example parquet",
        "comment": "the table's comment",
        "owner": "the owner",
        "created": "when the table was created, as Impala writes it",
        "location": "where the files are",
        "rows": "row count as of the last COMPUTE STATS; -1 or null when statistics were never computed",
        "files": "number of files, as of the last statistics",
        "size_bytes": "total size in bytes, as of the last statistics",
        "stats_computed_at": "when statistics were last computed (UTC)",
        "current_snapshot_at": "Iceberg: when the current snapshot was written (UTC)",
        "properties": "the table properties, without the very long ones",
        "column_stats": "only with column_stats: one object per column, under Impala's own column names",
        "partitions": "only with partitions: one object per partition, up to 500, under Impala's own column names",
        "partitions_truncated": "only with partitions: true when there are more than 500",
        "history": "only with history: the snapshots of an Iceberg table; null for any other table"})
    async def impala_get_table_details(table: str, database: str = "", column_stats: bool = False, partitions: bool = False,
                                   history: bool = False) -> dict:
        """Describe an Impala table beyond its columns: partition columns, table type and file format, whether it is
        an Iceberg table, row count and size as of the last statistics, when it was created, and its properties.

        Optional parts, each one more statement:
          column_stats  distinct values, nulls and sizes per column (from COMPUTE STATS; -1 means not computed)
          partitions    the partitions with their rows and files (up to 500)
          history       the snapshots of an Iceberg table: when the data was last changed
        """
        db = check_identifier(database or settings.impala_database, "database")
        name = check_identifier(table, "table")
        target = f"`{db}`.`{name}`"
        formatted = await run(sql, f"DESCRIBE FORMATTED {target}", settings.query_max_limit)
        details = {"database": db, "table": name, **table_details(formatted["rows"])}
        if column_stats:
            details["column_stats"] = records(await run(sql, f"SHOW COLUMN STATS {target}", settings.query_max_limit))
        if partitions:
            if details["partition_columns"] or details["iceberg"]:
                try:
                    listed = await run(sql, f"SHOW PARTITIONS {target}", MOST_DETAIL_ROWS + 1)
                except Exception as exc:
                    if "not partitioned" not in str(exc).lower():
                        raise
                    listed = {"columns": [], "rows": []}
                details["partitions"] = records(listed)
                details["partitions_truncated"] = len(listed["rows"]) > MOST_DETAIL_ROWS
            else:
                details["partitions"] = []
        if history:
            details["history"] = records(await run(sql, f"DESCRIBE HISTORY {target}", MOST_DETAIL_ROWS)) if details["iceberg"] else None
        return details
