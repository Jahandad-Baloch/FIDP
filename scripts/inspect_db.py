#!/usr/bin/env python3
# File:scripts/inspect_db.py
"""Database schema inspection tool for FIDP.

Extracts tables, columns, data types, nullability, primary keys,
foreign keys, indexes, and live row counts.

Usage:
    # Inspect all tables in the default database
    uv run python scripts/inspect_db.py

    # Inspect a specific table (e.g. jobs, documents, results)
    uv run python scripts/inspect_db.py --table jobs

    # Export complete schema metadata as JSON
    uv run python scripts/inspect_db.py --json

    # Target an explicit database connection URL
    uv run python scripts/inspect_db.py --url "postgresql+psycopg://fidp:fidp_secure_dev_password@localhost:5432/fidp"
"""

from __future__ import annotations

import argparse
import json
import socket
import sys
from typing import Any

from fidp_api.settings import get_settings
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine


def resolve_connection_url(override_url: str | None = None) -> str:
    """Resolves database URL, re-routing @postgres to @localhost if running on host."""
    url = override_url or get_settings().database_url
    if "@postgres:" in url or "@postgres/" in url:
        try:
            socket.gethostbyname("postgres")
        except (socket.gaierror, OSError):
            url = url.replace("@postgres:", "@localhost:").replace("@postgres/", "@localhost/")
    return url


def inspect_database(
    engine: Engine, target_table: str | None = None, num_rows: int = 10
) -> dict[str, Any]:
    """Inspects tables, columns, constraints, indexes, and sample row data using SQLAlchemy reflection."""
    inspector = inspect(engine)
    table_names = sorted(inspector.get_table_names())

    if target_table:
        if target_table not in table_names:
            print(f"Error: Table '{target_table}' not found in database.", file=sys.stderr)
            print(f"Available tables: {', '.join(table_names)}", file=sys.stderr)
            sys.exit(1)
        table_names = [target_table]

    schema_data: dict[str, Any] = {
        "dialect": engine.dialect.name,
        "database": engine.url.database,
        "host": engine.url.host,
        "tables": {},
    }

    with engine.connect() as conn:
        for tname in table_names:
            # 1. Fetch live row count
            try:
                row_count = conn.execute(text(f'SELECT COUNT(*) FROM "{tname}"')).scalar()
            except Exception:
                row_count = None

            # 2. Fetch Primary and Foreign Keys
            pk_constraint = inspector.get_pk_constraint(tname)
            pk_cols = set(pk_constraint.get("constrained_columns") or [])

            fk_map: dict[str, str] = {}
            for fk in inspector.get_foreign_keys(tname):
                target = f"{fk['referred_table']}({', '.join(fk['referred_columns'])})"
                for fk_col in fk["constrained_columns"]:
                    fk_map[fk_col] = target

            # 3. Fetch Columns (using col_info to prevent type shadowing)
            columns: list[dict[str, Any]] = []
            for col_info in inspector.get_columns(tname):
                col_name = str(col_info["name"])
                columns.append(
                    {
                        "name": col_name,
                        "type": str(col_info["type"]),
                        "nullable": col_info["nullable"],
                        "primary_key": col_name in pk_cols,
                        "default": str(col_info.get("default") or "")
                        if col_info.get("default")
                        else None,
                        "foreign_key": fk_map.get(col_name),
                    }
                )

            # 4. Fetch Indexes
            indexes: list[dict[str, Any]] = []
            for idx in inspector.get_indexes(tname):
                indexes.append(
                    {
                        "name": idx["name"],
                        "columns": idx["column_names"],
                        "unique": idx.get("unique", False),
                    }
                )

            # 5. Fetch first num_rows of table data
            try:
                result = conn.execute(
                    text(f'SELECT * FROM "{tname}" LIMIT :num_rows'), {"num_rows": num_rows}
                )
                rows = [dict(row._mapping) for row in result]
            except Exception:
                rows = []

            schema_data["tables"][tname] = {
                "row_count": row_count,
                "columns": columns,
                "indexes": indexes,
                "rows": rows,
            }

    return schema_data


def print_cli_report(schema_data: dict[str, Any]) -> None:
    """Formats and prints an ASCII table report of the database schema and sample rows."""
    dialect = schema_data["dialect"]
    db = schema_data["database"]
    host = schema_data["host"] or "local"
    tables = schema_data["tables"]

    # print("=" * 95)
    print(f" FIDP DATABASE SCHEMA INSPECTOR | Dialect: {dialect.upper()} | DB: {db} | Host: {host}")
    # print("=" * 95)
    print(f"Total Tables Discovered: {len(tables)}\n")

    for tname, tinfo in tables.items():
        row_count = f"{tinfo['row_count']:,}" if tinfo["row_count"] is not None else "N/A"
        print(f"┌── Table: {tname} (Rows: {row_count})")
        print("│")
        print(
            f"│  {'Column Name':<28} {'Data Type':<25} {'Null?':<8} {'PK?':<6} {'Foreign Key / Default'}"
        )
        # print(f"│  {'-' * 27} {'-' * 24} {'-' * 7} {'-' * 5} {'-' * 26}")
        print(f"│  {'-' * 8} ")

        for col_entry in tinfo["columns"]:
            cname = col_entry["name"]
            ctype = str(col_entry["type"])
            nullable = "YES" if col_entry["nullable"] else "NO"
            pk = "PRI" if col_entry["primary_key"] else ""

            extra = ""
            if col_entry["foreign_key"]:
                extra = f"-> {col_entry['foreign_key']}"
            elif col_entry["default"]:
                extra = f"default: {col_entry['default']}"

            print(f"│  {cname:<28} {ctype:<25} {nullable:<8} {pk:<6} {extra}")

        if tinfo["indexes"]:
            print("│")
            print("│  Indexes:")
            for idx in tinfo["indexes"]:
                uniq = "UNIQUE " if idx["unique"] else ""
                cols = ", ".join(idx["columns"])
                print(f"│    - {idx['name']}: {uniq}({cols})")

        if tname == "results":
            print("│")
            print(
                f"│  Skipping Sample Rows for `results` (only showing document_info for {len(tinfo['rows'])}):"
            )
            # for i, row in enumerate(tinfo["rows"], 1):
            # row_data_str = ", ".join(f"{k}={v!r}" for k, v in row.items())
            # print(f"│    {i:2d}. {row_data_str}")
            for _i, row in enumerate(tinfo["rows"], 1):
                print(row["document_info"])

        if tinfo.get("rows") and tname != "results":
            print("│")
            print(f"│  Sample Rows (showing {len(tinfo['rows'])}):")
            for i, row in enumerate(tinfo["rows"], 1):
                row_data_str = ", ".join(f"{k}={v!r}" for k, v in row.items())
                print(f"│    {i:2d}. {row_data_str}")

        # print("└" + "─" * 94 + "\n")
        print("└" + "─" * 10 + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect FIDP database schema and column metadata."
    )
    parser.add_argument("--table", "-t", type=str, help="Filter inspection to a single table name.")
    parser.add_argument("--url", type=str, help="Override database connection URL.")
    parser.add_argument(
        "--json", action="store_true", help="Print output as JSON instead of formatted tables."
    )
    args = parser.parse_args()

    url = resolve_connection_url(args.url)
    engine = create_engine(url, pool_pre_ping=True)

    try:
        data = inspect_database(engine, target_table=args.table)
    except Exception as exc:
        print(f"Connection error: {exc}", file=sys.stderr)
        sys.exit(1)
    finally:
        engine.dispose()

    if args.json:
        print(json.dumps(data, indent=2))
    else:
        print_cli_report(data)


if __name__ == "__main__":
    main()
