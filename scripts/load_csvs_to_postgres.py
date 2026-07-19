"""
Load sellers.csv, seller_payouts.csv, and logistics_costs.csv into Postgres.

Connects to the local Dockerized Postgres instance, (re)creates one table per
CSV with column types inferred from the file's contents, and bulk-loads the
rows via COPY. Prints a row count for each table after loading.
"""

import csv
import os
from datetime import date, datetime
from pathlib import Path

import psycopg2

DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "losode",
    "user": "postgres",
    "password": "losode123",
}

DATA_DIR = Path(__file__).resolve().parent.parent

# Column treated as the primary key for each table, if present.
PRIMARY_KEYS = {
    "sellers": "seller_id",
    "seller_payouts": "payout_id",
    "logistics_costs": "shipment_id",
}

TABLES = {
    "sellers": DATA_DIR / "sellers.csv",
    "seller_payouts": DATA_DIR / "seller_payouts.csv",
    "logistics_costs": DATA_DIR / "logistics_costs.csv",
}


def is_int(value: str) -> bool:
    try:
        int(value)
        return True
    except ValueError:
        return False


def is_float(value: str) -> bool:
    try:
        float(value)
        return True
    except ValueError:
        return False


def is_date(value: str) -> bool:
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            datetime.strptime(value, fmt)
            return True
        except ValueError:
            continue
    return False


def infer_column_type(values: list[str]) -> str:
    """Infer a Postgres column type from a list of non-empty string values."""
    if all(is_int(v) for v in values):
        return "INTEGER"
    if all(is_float(v) for v in values):
        return "NUMERIC"
    if all(is_date(v) for v in values):
        # "YYYY-MM" period columns are month-granularity; store as DATE anyway
        # is misleading, so keep those as TEXT and only promote real dates.
        if all(len(v) == 10 for v in values):
            return "DATE"
        return "TEXT"
    return "TEXT"


def infer_schema(csv_path: Path) -> dict[str, str]:
    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        columns = reader.fieldnames
        values_by_column: dict[str, list[str]] = {c: [] for c in columns}
        for row in reader:
            for c in columns:
                v = row[c].strip()
                if v:
                    values_by_column[c].append(v)

    return {c: infer_column_type(values_by_column[c]) for c in columns}


def create_table(cur, table_name: str, schema: dict[str, str]) -> None:
    pk = PRIMARY_KEYS.get(table_name)
    col_defs = []
    for col, col_type in schema.items():
        suffix = " PRIMARY KEY" if col == pk else ""
        col_defs.append(f'"{col}" {col_type}{suffix}')

    cur.execute(f'DROP TABLE IF EXISTS "{table_name}"')
    cur.execute(f'CREATE TABLE "{table_name}" ({", ".join(col_defs)})')


def load_csv(cur, table_name: str, csv_path: Path) -> None:
    with open(csv_path, "r", encoding="utf-8") as fh:
        cur.copy_expert(
            f'COPY "{table_name}" FROM STDIN WITH (FORMAT csv, HEADER true)',
            fh,
        )


def main() -> None:
    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = False
    try:
        with conn.cursor() as cur:
            for table_name, csv_path in TABLES.items():
                if not csv_path.exists():
                    raise FileNotFoundError(f"Missing CSV: {csv_path}")

                schema = infer_schema(csv_path)
                create_table(cur, table_name, schema)
                load_csv(cur, table_name, csv_path)

                cur.execute(f'SELECT COUNT(*) FROM "{table_name}"')
                (count,) = cur.fetchone()
                print(f"{table_name}: loaded {count} rows")

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
