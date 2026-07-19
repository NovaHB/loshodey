"""
Reset the losode-dev Shopify store's product catalog to match sellers.csv.

Steps:
  1. Delete all existing products in the store (clears the 17 sample
     products Shopify seeds new dev stores with).
  2. Read sellers.csv (seller_name, category) for all sellers.
  3. Create 2-3 realistic fashion products per seller via
     POST /admin/api/2024-10/products.json, with vendor=seller_name and
     product_type=seller's category.

Requires the access token via the SHOPIFY_ACCESS_TOKEN environment variable
(never hardcode shpat_ tokens in source). Set it before running, e.g.:

    PowerShell:  $env:SHOPIFY_ACCESS_TOKEN = "shpat_..."
    bash:        export SHOPIFY_ACCESS_TOKEN="shpat_..."
"""

import csv
import os
import random
import sys
import time
from pathlib import Path

import requests

STORE = "losode-dev.myshopify.com"
API_VERSION = "2024-10"
BASE_URL = f"https://{STORE}/admin/api/{API_VERSION}"
REQUEST_DELAY_SECONDS = 0.5

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SELLERS_CSV_CANDIDATES = [
    PROJECT_ROOT / "losode-seed" / "sellers.csv",
    PROJECT_ROOT / "sellers.csv",
]

PRODUCT_NAMES_BY_CATEGORY = {
    "Womenswear": [
        "Ankara Print Wrap Dress",
        "Silk Wide-Leg Trousers",
        "Tailored Blazer Dress",
        "Off-Shoulder Maxi Dress",
        "Pleated Midi Skirt",
        "Satin Slip Dress",
        "Kaftan Tunic Dress",
        "High-Waist Palazzo Pants",
    ],
    "Menswear": [
        "Slim-Fit Linen Shirt",
        "Tailored Wool Blazer",
        "Ankara Print Shirt",
        "Classic Tapered Chinos",
        "Embroidered Agbada Set",
        "Merino Wool Sweater",
        "Denim Trucker Jacket",
        "Structured Bomber Jacket",
    ],
    "Footwear": [
        "Leather Chelsea Boots",
        "Woven Raffia Sandals",
        "Pointed-Toe Pumps",
        "Suede Loafers",
        "Ankle Strap Heels",
        "Canvas Low-Top Sneakers",
        "Block Heel Mules",
        "Leather Derby Shoes",
    ],
    "Accessories": [
        "Beaded Statement Necklace",
        "Structured Leather Tote",
        "Silk Printed Headwrap",
        "Woven Straw Hat",
        "Gold-Plated Hoop Earrings",
        "Leather Crossbody Bag",
        "Embellished Clutch Bag",
        "Adjustable Leather Belt",
    ],
    "Beauty": [
        "Shea Butter Body Cream",
        "Vitamin C Brightening Serum",
        "Matte Liquid Lipstick",
        "Argan Oil Hair Treatment",
        "Mineral Pressed Powder",
        "Rose Clay Face Mask",
        "Hydrating Lip Oil",
        "Cocoa Butter Body Scrub",
    ],
}

DESCRIPTION_TEMPLATES = [
    "A {title_lower} from {seller_name}, designed for everyday elegance and versatile styling.",
    "This {title_lower} by {seller_name} blends quality craftsmanship with contemporary {category_lower} style.",
    "{seller_name} presents a {title_lower}, made to be a standout piece in any {category_lower} wardrobe.",
    "Effortlessly chic, this {title_lower} from {seller_name} is a must-have addition to your collection.",
]


def resolve_sellers_csv() -> Path:
    for candidate in SELLERS_CSV_CANDIDATES:
        if candidate.exists():
            return candidate
    sys.exit(
        "Error: could not find sellers.csv. Looked in:\n"
        + "\n".join(f"  - {c}" for c in SELLERS_CSV_CANDIDATES)
    )


def read_sellers(csv_path: Path) -> list[dict]:
    with open(csv_path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return [
            {"seller_name": row["seller_name"], "category": row["category"]}
            for row in reader
        ]


def get_all_product_ids(session: requests.Session) -> list[int]:
    ids = []
    url = f"{BASE_URL}/products.json"
    params = {"limit": 250, "fields": "id"}

    while url:
        resp = session.get(url, params=params, timeout=30)
        resp.raise_for_status()
        ids.extend(p["id"] for p in resp.json().get("products", []))

        next_url = None
        for part in resp.headers.get("Link", "").split(","):
            if 'rel="next"' in part:
                next_url = part[part.find("<") + 1 : part.find(">")]
                break
        url = next_url
        params = None

    return ids


def delete_existing_products(session: requests.Session) -> None:
    ids = get_all_product_ids(session)
    print(f"Found {len(ids)} existing products to delete.")

    for i, product_id in enumerate(ids, start=1):
        resp = session.delete(f"{BASE_URL}/products/{product_id}.json", timeout=30)
        resp.raise_for_status()
        print(f"  [{i}/{len(ids)}] deleted product {product_id}")
        time.sleep(REQUEST_DELAY_SECONDS)

    print("Existing products deleted.\n")


def build_product_payload(seller_name: str, category: str) -> dict:
    options = PRODUCT_NAMES_BY_CATEGORY.get(category, PRODUCT_NAMES_BY_CATEGORY["Accessories"])
    title = random.choice(options)
    price = round(random.uniform(35, 150), 2)
    description = random.choice(DESCRIPTION_TEMPLATES).format(
        title_lower=title.lower(),
        seller_name=seller_name,
        category_lower=category.lower(),
    )

    return {
        "product": {
            "title": title,
            "vendor": seller_name,
            "product_type": category,
            "body_html": f"<p>{description}</p>",
            "variants": [{"price": f"{price:.2f}"}],
        }
    }


def create_products_for_sellers(session: requests.Session, sellers: list[dict]) -> int:
    created_count = 0

    for seller in sellers:
        seller_name = seller["seller_name"]
        category = seller["category"]
        num_products = random.randint(2, 3)

        for _ in range(num_products):
            payload = build_product_payload(seller_name, category)
            resp = session.post(f"{BASE_URL}/products.json", json=payload, timeout=30)
            resp.raise_for_status()
            product = resp.json()["product"]
            price = product["variants"][0]["price"]

            print(
                f"  created '{product['title']}' | vendor={seller_name} | "
                f"type={category} | price=${price}"
            )
            created_count += 1
            time.sleep(REQUEST_DELAY_SECONDS)

    return created_count


def main() -> None:
    access_token = os.environ.get("SHOPIFY_ACCESS_TOKEN")
    if not access_token:
        sys.exit(
            "Error: SHOPIFY_ACCESS_TOKEN environment variable is not set.\n"
            'PowerShell: $env:SHOPIFY_ACCESS_TOKEN = "shpat_..."'
        )

    sellers_csv = resolve_sellers_csv()
    sellers = read_sellers(sellers_csv)
    print(f"Loaded {len(sellers)} sellers from {sellers_csv}\n")

    session = requests.Session()
    session.headers.update(
        {
            "X-Shopify-Access-Token": access_token,
            "Content-Type": "application/json",
        }
    )

    delete_existing_products(session)

    print("Creating products...")
    total_created = create_products_for_sellers(session, sellers)

    print(f"\nTotal products created: {total_created}")


if __name__ == "__main__":
    main()
