"""
Simulate recent order activity in the losode-dev Shopify store, driven by
seller_payouts.csv (the same "implied orders from gross sales" logic used
in generate_seller_ledger.py's logistics step).

Steps:
  1. Fetch all current products via GET /admin/api/2024-10/products.json,
     keyed by vendor (seller_name), with each variant's id and price.
  2. Read seller_payouts.csv and keep only the 2 most recent periods
     (months) present in the file — recent activity, not full history.
  3. For each seller-month row in that filtered set:
       - look up the seller's products by vendor
       - implied_orders = max(1, round((gross_sales_usd / assumed_aov) * noise))
         (assumed_aov=65, same as generate_seller_ledger.py's
         generate_logistics())
       - create one Shopify order per implied order via
         POST /admin/api/2024-10/orders.json, with 1-3 random line items
         from that seller's products, a random fake customer
         (@example.com), financial_status="paid", and a random date
         within that seller-month.
  4. Print progress every 10 orders created.
  5. Print a final sanity check: total orders, sum of order values, vs.
     sum of gross_sales_usd for the filtered rows (should be close, not
     exact — that's expected given the AOV approximation and noise).

Requires the access token via the SHOPIFY_ACCESS_TOKEN environment variable
(never hardcode shpat_ tokens in source). Set it before running, e.g.:

    PowerShell:  $env:SHOPIFY_ACCESS_TOKEN = "shpat_..."
    bash:        export SHOPIFY_ACCESS_TOKEN="shpat_..."
"""

import argparse
import csv
import os
import random
import sys
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import requests

STORE = "losode-dev.myshopify.com"
API_VERSION = "2024-10"
BASE_URL = f"https://{STORE}/admin/api/{API_VERSION}"
REQUEST_DELAY_SECONDS = 1.0
ASSUMED_AOV = 65
NUM_RECENT_PERIODS = 2

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SELLERS_CSV_CANDIDATES = [
    PROJECT_ROOT / "losode-seed" / "sellers.csv",
    PROJECT_ROOT / "sellers.csv",
]
SELLER_PAYOUTS_CSV_CANDIDATES = [
    PROJECT_ROOT / "losode-seed" / "seller_payouts.csv",
    PROJECT_ROOT / "seller_payouts.csv",
]

FIRST_NAMES = [
    "James", "Mary", "Chidi", "Ngozi", "Kwame", "Abena", "Tunde", "Fatima",
    "David", "Sarah", "Emeka", "Amaka", "Kojo", "Aisha", "Bode", "Grace",
    "Michael", "Linda", "Chinedu", "Blessing",
]
LAST_NAMES = [
    "Okafor", "Mensah", "Adeyemi", "Williams", "Boateng", "Eze", "Johnson",
    "Nwosu", "Owusu", "Bello", "Asante", "Okoro", "Brown", "Danso", "Uche",
]


def resolve_csv(candidates: list[Path]) -> Path:
    for candidate in candidates:
        if candidate.exists():
            return candidate
    sys.exit(
        "Error: could not find "
        f"{candidates[-1].name}. Looked in:\n"
        + "\n".join(f"  - {c}" for c in candidates)
    )


def read_sellers(csv_path: Path) -> dict[str, str]:
    """Returns {seller_id: seller_name}."""
    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return {row["seller_id"]: row["seller_name"] for row in reader}


def read_recent_payouts(csv_path: Path, num_periods: int) -> list[dict]:
    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)

    recent_periods = sorted({row["period"] for row in rows})[-num_periods:]
    filtered = [row for row in rows if row["period"] in recent_periods]
    return filtered


def request_with_retry(
    session: requests.Session, method: str, url: str, **kwargs
) -> requests.Response:
    """Shopify's leaky-bucket rate limit means bursts of calls (e.g. right
    after paginating through all products, or a prior run that already
    spent the bucket) can trigger 429s even with a fixed delay between
    requests. Back off exponentially (on top of Retry-After) and try again
    rather than failing the whole run."""
    max_retries = 10

    for attempt in range(max_retries + 1):
        resp = session.request(method, url, timeout=30, **kwargs)
        if resp.status_code != 429:
            resp.raise_for_status()
            return resp

        retry_after = float(resp.headers.get("Retry-After", 2))
        wait_seconds = max(retry_after, 2 * (attempt + 1))
        wait_seconds = min(wait_seconds, 30)
        print(f"  rate limited (429) — waiting {wait_seconds:.1f}s before retry...")
        time.sleep(wait_seconds)

    resp.raise_for_status()
    return resp


def fetch_products_by_vendor(session: requests.Session) -> dict[str, list[dict]]:
    """Returns {vendor: [{"product_id", "variant_id", "price"}, ...]}."""
    by_vendor = defaultdict(list)
    url = f"{BASE_URL}/products.json"
    params = {"limit": 250}

    while url:
        resp = request_with_retry(session, "GET", url, params=params)
        payload = resp.json()

        for product in payload.get("products", []):
            vendor = product.get("vendor")
            for variant in product.get("variants") or []:
                by_vendor[vendor].append(
                    {
                        "product_id": product["id"],
                        "variant_id": variant["id"],
                        "price": float(variant["price"]),
                    }
                )

        next_url = None
        for part in resp.headers.get("Link", "").split(","):
            if 'rel="next"' in part:
                next_url = part[part.find("<") + 1 : part.find(">")]
                break
        url = next_url
        params = None

    return by_vendor


def implied_order_count(gross_sales_usd: float, max_per_seller_month: int | None = None) -> int:
    """Same logic as generate_seller_ledger.py's generate_logistics(),
    optionally capped (e.g. for smaller test runs)."""
    noise = random.gauss(1.0, 0.1)
    count = max(1, round((gross_sales_usd / ASSUMED_AOV) * noise))
    if max_per_seller_month is not None:
        count = min(count, max_per_seller_month)
    return count


def random_date_in_period(period: str) -> date:
    period_start = date.fromisoformat(f"{period}-01")
    next_month = (period_start.month % 12) + 1
    next_month_year = period_start.year + (1 if next_month == 1 else 0)
    period_end = date(next_month_year, next_month, 1) - timedelta(days=1)
    day_offset = random.randint(0, (period_end - period_start).days)
    return period_start + timedelta(days=day_offset)


def build_fake_customer() -> dict:
    first_name = random.choice(FIRST_NAMES)
    last_name = random.choice(LAST_NAMES)
    email = f"{first_name.lower()}.{last_name.lower()}{random.randint(1, 9999)}@example.com"
    return {"first_name": first_name, "last_name": last_name, "email": email}


def build_order_payload(seller_products: list[dict], period: str) -> dict:
    num_line_items = random.randint(1, min(3, len(seller_products)))
    chosen = random.sample(seller_products, k=num_line_items)
    line_items = [
        {"variant_id": product["variant_id"], "quantity": 1} for product in chosen
    ]

    order_date = random_date_in_period(period)
    # Time-of-day doesn't matter for this simulation, but Shopify expects
    # a full timestamp.
    created_at = f"{order_date.isoformat()}T12:00:00-00:00"

    customer = build_fake_customer()

    return {
        "order": {
            "line_items": line_items,
            "customer": customer,
            "email": customer["email"],
            "financial_status": "paid",
            "created_at": created_at,
            "processed_at": created_at,
        }
    }


def create_orders(
    session: requests.Session,
    payouts: list[dict],
    seller_names: dict[str, str],
    products_by_vendor: dict[str, list[dict]],
    max_orders_per_seller_month: int | None = None,
) -> tuple[int, float]:
    total_created = 0
    total_order_value = 0.0

    for payout in payouts:
        seller_id = payout["seller_id"]
        period = payout["period"]
        gross_sales_usd = float(payout["gross_sales_usd"])
        vendor = seller_names.get(seller_id)

        seller_products = products_by_vendor.get(vendor) if vendor else None
        if not seller_products:
            print(f"  skipping {vendor or seller_id} ({period}): no products found")
            continue

        num_orders = implied_order_count(gross_sales_usd, max_orders_per_seller_month)

        for _ in range(num_orders):
            payload = build_order_payload(seller_products, period)
            resp = request_with_retry(session, "POST", f"{BASE_URL}/orders.json", json=payload)
            order = resp.json()["order"]

            total_created += 1
            total_order_value += float(order["total_price"])

            if total_created % 10 == 0:
                print(f"  ... {total_created} orders created so far")

            time.sleep(REQUEST_DELAY_SECONDS)

    return total_created, total_order_value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Simulate recent order activity in losode-dev Shopify store."
    )
    parser.add_argument(
        "--periods",
        type=int,
        default=NUM_RECENT_PERIODS,
        help=f"Number of most-recent periods (months) to include (default: {NUM_RECENT_PERIODS}).",
    )
    parser.add_argument(
        "--max-orders-per-seller-month",
        type=int,
        default=None,
        help="Cap on orders generated per seller-month (default: no cap).",
    )
    parser.add_argument(
        "--limit-sellers",
        type=int,
        default=None,
        help="Only include the first N sellers, sorted by seller_id (default: all).",
    )
    return parser.parse_args()


def main() -> None:
    access_token = os.environ.get("SHOPIFY_ACCESS_TOKEN")
    if not access_token:
        sys.exit(
            "Error: SHOPIFY_ACCESS_TOKEN environment variable is not set.\n"
            'PowerShell: $env:SHOPIFY_ACCESS_TOKEN = "shpat_..."'
        )

    args = parse_args()

    sellers_csv = resolve_csv(SELLERS_CSV_CANDIDATES)
    payouts_csv = resolve_csv(SELLER_PAYOUTS_CSV_CANDIDATES)

    seller_names = read_sellers(sellers_csv)
    payouts = read_recent_payouts(payouts_csv, args.periods)

    if args.limit_sellers is not None:
        allowed_seller_ids = set(sorted(seller_names)[: args.limit_sellers])
        payouts = [row for row in payouts if row["seller_id"] in allowed_seller_ids]

    periods_used = sorted({row["period"] for row in payouts})
    print(
        f"Loaded {len(payouts)} seller-month rows for periods {periods_used} "
        f"from {payouts_csv}\n"
    )

    session = requests.Session()
    session.headers.update(
        {
            "X-Shopify-Access-Token": access_token,
            "Content-Type": "application/json",
        }
    )

    print("Fetching current products from Shopify...")
    products_by_vendor = fetch_products_by_vendor(session)
    print(f"Found products for {len(products_by_vendor)} vendors.\n")

    print("Creating orders...")
    total_created, total_order_value = create_orders(
        session,
        payouts,
        seller_names,
        products_by_vendor,
        max_orders_per_seller_month=args.max_orders_per_seller_month,
    )

    filtered_gross_sales = sum(float(row["gross_sales_usd"]) for row in payouts)

    print(f"\nTotal orders created: {total_created}")
    print(f"Sum of order values:        ${total_order_value:,.2f}")
    print(f"Sum of gross_sales_usd:     ${filtered_gross_sales:,.2f} (filtered rows)")
    print(
        "(These should be close, not exact — orders are built from priced "
        "products, not the exact gross_sales figure.)"
    )


if __name__ == "__main__":
    main()
