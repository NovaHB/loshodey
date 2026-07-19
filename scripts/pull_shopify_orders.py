"""
Pull all orders from the Shopify Admin API and flatten to one row per
line item, so the output can be checked against sellers.csv (by vendor
name) and joined against seller_payouts.csv downstream.

Reads:   Shopify Admin REST API, GET /admin/api/{version}/orders.json?status=any
Writes:  data/raw_shopify_orders.json (one row per line item)
         data/raw_shopify_orders.csv  (same rows, flat CSV)

Requires the access token via the SHOPIFY_ACCESS_TOKEN environment variable
(never hardcode shpat_ tokens in source). Set it before running, e.g.:

    PowerShell:  $env:SHOPIFY_ACCESS_TOKEN = "shpat_..."
    bash:        export SHOPIFY_ACCESS_TOKEN="shpat_..."
"""

import csv
import json
import os
import sys
import time
from pathlib import Path

import requests

STORE = "losode-dev.myshopify.com"
API_VERSION = "2024-10"
BASE_URL = f"https://{STORE}/admin/api/{API_VERSION}"

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
JSON_OUTPUT_PATH = DATA_DIR / "raw_shopify_orders.json"
CSV_OUTPUT_PATH = DATA_DIR / "raw_shopify_orders.csv"

CSV_FIELDS = [
    "order_number",
    "created_at",
    "financial_status",
    "customer_email",
    "customer_first_name",
    "customer_last_name",
    "total_price",
    "currency",
    "product_title",
    "vendor",
    "quantity",
    "price",
]


def request_with_retry(
    session: requests.Session, method: str, url: str, **kwargs
) -> requests.Response:
    """Shopify's leaky-bucket rate limit can trigger 429s even with a
    delay between requests. Respect Retry-After (falling back to
    exponential backoff) and try again rather than failing the run."""
    max_retries = 10

    for attempt in range(max_retries + 1):
        resp = session.request(method, url, timeout=30, **kwargs)
        if resp.status_code != 429:
            resp.raise_for_status()
            return resp

        retry_after = float(resp.headers.get("Retry-After", 2))
        wait_seconds = min(max(retry_after, 2 * (attempt + 1)), 30)
        print(f"  rate limited (429) — waiting {wait_seconds:.1f}s before retry...")
        time.sleep(wait_seconds)

    resp.raise_for_status()
    return resp


def fetch_all_orders(session: requests.Session) -> list[dict]:
    all_orders = []
    url = f"{BASE_URL}/orders.json"
    params = {"limit": 250, "status": "any"}

    while url:
        resp = request_with_retry(session, "GET", url, params=params)
        payload = resp.json()
        all_orders.extend(payload.get("orders", []))

        # Shopify paginates via a Link header (rel="next"), not a body field.
        next_url = None
        for part in resp.headers.get("Link", "").split(","):
            if 'rel="next"' in part:
                next_url = part[part.find("<") + 1 : part.find(">")]
                break
        url = next_url
        params = None  # page info is already encoded in next_url

    return all_orders


def flatten_orders_to_line_items(orders: list[dict]) -> list[dict]:
    rows = []

    for order in orders:
        customer = order.get("customer") or {}

        for line_item in order.get("line_items", []):
            rows.append(
                {
                    "order_number": order.get("order_number"),
                    "created_at": order.get("created_at"),
                    "financial_status": order.get("financial_status"),
                    "customer_email": order.get("email") or customer.get("email"),
                    "customer_first_name": customer.get("first_name"),
                    "customer_last_name": customer.get("last_name"),
                    "total_price": order.get("total_price"),
                    "currency": order.get("currency"),
                    "product_title": line_item.get("title"),
                    "vendor": line_item.get("vendor"),
                    "quantity": line_item.get("quantity"),
                    "price": line_item.get("price"),
                }
            )

    return rows


def save_json(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=2)


def save_csv(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    access_token = os.environ.get("SHOPIFY_ACCESS_TOKEN")
    if not access_token:
        sys.exit(
            "Error: SHOPIFY_ACCESS_TOKEN environment variable is not set.\n"
            'PowerShell: $env:SHOPIFY_ACCESS_TOKEN = "shpat_..."'
        )

    session = requests.Session()
    session.headers.update(
        {
            "X-Shopify-Access-Token": access_token,
            "Content-Type": "application/json",
        }
    )

    print("Fetching orders from Shopify...")
    orders = fetch_all_orders(session)
    print(f"Fetched {len(orders)} orders.\n")

    rows = flatten_orders_to_line_items(orders)

    save_json(rows, JSON_OUTPUT_PATH)
    save_csv(rows, CSV_OUTPUT_PATH)

    unique_vendors = sorted({row["vendor"] for row in rows if row["vendor"]})

    print(f"Total orders pulled:    {len(orders)}")
    print(f"Total line items:       {len(rows)}")
    print(f"Unique vendors ({len(unique_vendors)}):")
    for vendor in unique_vendors:
        print(f"  - {vendor}")

    print(f"\nSaved {JSON_OUTPUT_PATH}")
    print(f"Saved {CSV_OUTPUT_PATH}")


if __name__ == "__main__":
    main()
