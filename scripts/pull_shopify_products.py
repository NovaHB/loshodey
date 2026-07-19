"""
Pull all products from the Shopify Admin API and save the raw response.

Reads:   Shopify Admin REST API, GET /admin/api/{version}/products.json
Writes:  data/raw_shopify_products.json (full raw response, all pages)

Requires the access token via the SHOPIFY_ACCESS_TOKEN environment variable
(never hardcode shpat_ tokens in source). Set it before running, e.g.:

    PowerShell:  $env:SHOPIFY_ACCESS_TOKEN = "shpat_..."
    bash:        export SHOPIFY_ACCESS_TOKEN="shpat_..."
"""

import json
import os
import sys
from pathlib import Path

import requests

STORE = "losode-dev.myshopify.com"
API_VERSION = "2024-10"
BASE_URL = f"https://{STORE}/admin/api/{API_VERSION}/products.json"

OUTPUT_PATH = Path(__file__).resolve().parent.parent / "data" / "raw_shopify_products.json"


def fetch_all_products(access_token: str) -> list[dict]:
    headers = {
        "X-Shopify-Access-Token": access_token,
        "Content-Type": "application/json",
    }

    all_products = []
    url = BASE_URL
    params = {"limit": 250}

    while url:
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        resp.raise_for_status()

        payload = resp.json()
        all_products.extend(payload.get("products", []))

        # Shopify paginates via a Link header (rel="next"), not a body field.
        next_url = None
        link_header = resp.headers.get("Link", "")
        for part in link_header.split(","):
            if 'rel="next"' in part:
                next_url = part[part.find("<") + 1 : part.find(">")]
                break

        url = next_url
        params = None  # page info is already encoded in next_url

    return all_products


def main() -> None:
    access_token = os.environ.get("SHOPIFY_ACCESS_TOKEN")
    if not access_token:
        sys.exit(
            "Error: SHOPIFY_ACCESS_TOKEN environment variable is not set.\n"
            'PowerShell: $env:SHOPIFY_ACCESS_TOKEN = "shpat_..."'
        )

    products = fetch_all_products(access_token)

    print(f"Total products found: {len(products)}")
    for product in products:
        variants = product.get("variants") or []
        first_price = variants[0].get("price") if variants else "N/A"
        print(
            f"- {product.get('title')} | vendor={product.get('vendor')} | "
            f"type={product.get('product_type')} | price={first_price}"
        )

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as fh:
        json.dump({"products": products}, fh, indent=2)

    print(f"\nSaved raw response to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
