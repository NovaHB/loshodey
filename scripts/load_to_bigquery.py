"""
Load Shopify order data and the seller ledger tables into BigQuery.

Sources:
  - data/raw_shopify_orders.csv         (flattened Shopify orders, one row
                                          per line item)
  - Postgres tables sellers, seller_payouts, logistics_costs (loaded there
    by load_csvs_to_postgres.py)

Destination: BigQuery dataset africa-growth-lens.loshodey (location US)
  - loshodey.raw_shopify_orders
  - loshodey.raw_sellers
  - loshodey.raw_seller_payouts
  - loshodey.raw_logistics_costs

Auth: service account key file (path below). Loads are autodetected-schema,
write-truncate (each run replaces the table contents).
"""

import csv
import io
from pathlib import Path

import psycopg2
from google.cloud import bigquery
from google.oauth2 import service_account

SERVICE_ACCOUNT_KEY_PATH = Path(r"C:\Users\NOVEMH\.dbt\africa-growth-lens-94c792f80cfd.json")
PROJECT_ID = "africa-growth-lens"
DATASET_ID = "loshodey"
DATASET_LOCATION = "US"

DATA_DIR = Path(__file__).resolve().parent.parent
ORDERS_CSV_PATH = DATA_DIR / "data" / "raw_shopify_orders.csv"

DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "losode",
    "user": "postgres",
    "password": "losode123",
}

# table_name in BigQuery -> source table name in Postgres
POSTGRES_TABLES = {
    "raw_sellers": "sellers",
    "raw_seller_payouts": "seller_payouts",
    "raw_logistics_costs": "logistics_costs",
}

# Expected row counts, for the final sanity check (from the known source data).
EXPECTED_COUNTS = {
    "raw_shopify_orders": 122,  # 58 orders / 122 line items
    "raw_sellers": 40,
    "raw_seller_payouts": 385,
    "raw_logistics_costs": 14316,
}


def build_client() -> bigquery.Client:
    if not SERVICE_ACCOUNT_KEY_PATH.exists():
        raise FileNotFoundError(f"Service account key not found: {SERVICE_ACCOUNT_KEY_PATH}")

    credentials = service_account.Credentials.from_service_account_file(
        str(SERVICE_ACCOUNT_KEY_PATH)
    )
    return bigquery.Client(project=PROJECT_ID, credentials=credentials)


def ensure_dataset(client: bigquery.Client) -> None:
    dataset_ref = bigquery.DatasetReference(PROJECT_ID, DATASET_ID)
    dataset = bigquery.Dataset(dataset_ref)
    dataset.location = DATASET_LOCATION
    client.create_dataset(dataset, exists_ok=True)
    print(f"Dataset {PROJECT_ID}.{DATASET_ID} ready (location={DATASET_LOCATION}).")


def load_csv_file(client: bigquery.Client, csv_path: Path, table_name: str) -> None:
    if not csv_path.exists():
        raise FileNotFoundError(f"Missing CSV: {csv_path}")

    table_id = f"{PROJECT_ID}.{DATASET_ID}.{table_name}"
    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.CSV,
        skip_leading_rows=1,
        autodetect=True,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
    )

    with open(csv_path, "rb") as fh:
        job = client.load_table_from_file(fh, table_id, job_config=job_config)
    job.result()
    print(f"Loaded {csv_path.name} -> {table_id}")


def postgres_table_to_csv_buffer(cur, table_name: str) -> io.BytesIO:
    cur.execute(f'SELECT * FROM "{table_name}"')
    columns = [desc[0] for desc in cur.description]

    text_buffer = io.StringIO()
    writer = csv.writer(text_buffer)
    writer.writerow(columns)
    writer.writerows(cur.fetchall())

    return io.BytesIO(text_buffer.getvalue().encode("utf-8"))


def load_postgres_tables(client: bigquery.Client) -> None:
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            for bq_table_name, pg_table_name in POSTGRES_TABLES.items():
                buffer = postgres_table_to_csv_buffer(cur, pg_table_name)

                table_id = f"{PROJECT_ID}.{DATASET_ID}.{bq_table_name}"
                job_config = bigquery.LoadJobConfig(
                    source_format=bigquery.SourceFormat.CSV,
                    skip_leading_rows=1,
                    autodetect=True,
                    write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
                )
                job = client.load_table_from_file(buffer, table_id, job_config=job_config)
                job.result()
                print(f"Loaded Postgres.{pg_table_name} -> {table_id}")
    finally:
        conn.close()


def print_row_counts(client: bigquery.Client) -> None:
    print("\n--- Row counts ---")
    all_match = True

    for table_name, expected in EXPECTED_COUNTS.items():
        table_id = f"{PROJECT_ID}.{DATASET_ID}.{table_name}"
        query = f"SELECT COUNT(*) AS row_count FROM `{table_id}`"
        (row,) = client.query(query).result()
        actual = row.row_count

        status = "OK" if actual == expected else "MISMATCH"
        if actual != expected:
            all_match = False
        print(f"{table_name}: {actual} rows (expected {expected}) [{status}]")

    if not all_match:
        print("\nWarning: one or more tables did not match the expected row count.")


def main() -> None:
    client = build_client()
    ensure_dataset(client)

    load_csv_file(client, ORDERS_CSV_PATH, "raw_shopify_orders")
    load_postgres_tables(client)

    print_row_counts(client)


if __name__ == "__main__":
    main()
