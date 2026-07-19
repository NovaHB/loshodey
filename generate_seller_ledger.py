"""
generate_seller_ledger.py

WHAT THIS SCRIPT DOES
----------------------
Losode is a marketplace — designers/sellers list products, buyers purchase
them, and Losode takes a commission. That ledger (who sold what, what they're
owed, what it cost to ship) doesn't live in Shopify. In a real early-stage
company it usually lives in a Postgres database (or a spreadsheet pretending
to be one). This script generates that data.

It builds THREE related tables, the same way they'd relate in a real
database via foreign keys:

    sellers            -> one row per seller (a "dimension" table — 
                           describes WHO is selling)
    seller_payouts      -> one row per seller per month (a "fact" table —
                           records WHAT HAPPENED: sales, commission, payout)
    logistics_costs     -> one row per shipment (another "fact" table —
                           the cost of getting each order to the buyer)

The key design choice: these tables are NOT independent random data.
seller_payouts.gross_sales_usd drives how many shipments show up in
logistics_costs for that seller in that month. That's what makes this
"internally consistent" — the numbers actually relate to each other,
like a real business's data would.

OUTPUT: three CSV files, ready to load into Postgres in the next step.
"""

import random
import numpy as np
import pandas as pd
from datetime import date, timedelta

# ---------------------------------------------------------------------------
# STEP 0 — Make this reproducible
# ---------------------------------------------------------------------------
# Setting a fixed "seed" means every time you run this script, you get the
# EXACT same random numbers. Without this, every run would generate different
# data, which makes debugging and comparing results impossible.
SEED = 42
random.seed(SEED)
np.random.seed(SEED)


# ---------------------------------------------------------------------------
# STEP 1 — Build the SELLERS table (the dimension table)
# ---------------------------------------------------------------------------
# This describes WHO is selling on Losode. It changes slowly — a seller
# doesn't change country or category every day. That's what makes it a
# dimension table, same concept as stg_wdi_countries in your dbt projects.

def generate_sellers(n_sellers=40):
    """
    Creates n_sellers fake fashion businesses, each with:
    - a plausible brand name
    - a home country (weighted toward Nigeria, since that's Losode's base,
      with some presence in Ghana/Kenya/South Africa — matching their
      real expansion pattern)
    - a product category
    - a join date (spread across the last 24 months)
    - a commission tier (bigger/older sellers negotiate lower commission —
      this is realistic: marketplaces almost always tier their take rate)
    """

    # Building blocks for brand names — combining African-language-inspired
    # root words with fashion-related suffixes gives us names that feel
    # authentic without needing an external name-generation library.
    name_roots = [
        "Ade", "Zola", "Kesi", "Nia", "Tobi", "Amara", "Zuri", "Lumo",
        "Kofi", "Nala", "Sade", "Ifeoma", "Bimi", "Tayo", "Chike", "Ama"
    ]
    name_suffixes = [
        "Couture", "Threads", "Atelier", "Studio", "Wear", "Collective",
        "Designs", "House", "Label", "Style"
    ]

    # Countries weighted to match Losode's actual footprint: mostly Nigeria,
    # with smaller presence elsewhere. random.choices() lets us pick with
    # weighted probability instead of every country being equally likely.
    countries = ["Nigeria", "Ghana", "Kenya", "South Africa"]
    country_weights = [0.55, 0.20, 0.15, 0.10]  # must sum to 1.0

    categories = ["Womenswear", "Menswear", "Accessories", "Beauty", "Footwear"]

    # Commission tiers: newer/smaller sellers pay the standard rate,
    # established sellers negotiate a discount. This mirrors real
    # marketplace economics (Amazon, Etsy, Jumia all do this).
    tiers = [
        {"tier": "Standard", "commission_rate": 0.18, "weight": 0.60},
        {"tier": "Growth",   "commission_rate": 0.14, "weight": 0.30},
        {"tier": "Premium",  "commission_rate": 0.10, "weight": 0.10},
    ]
    tier_names = [t["tier"] for t in tiers]
    tier_rates = {t["tier"]: t["commission_rate"] for t in tiers}
    tier_weights = [t["weight"] for t in tiers]

    today = date.today()
    rows = []
    used_names = set()  # tracks every name already assigned, so we can enforce uniqueness

    for i in range(1, n_sellers + 1):
        # Build a brand name from the root + suffix combo, but keep redrawing
        # if we land on a name that's already been used. With 16 roots x 10
        # suffixes = 160 combinations and 40 sellers, collisions are likely
        # by chance (this is exactly what happened before this fix: two
        # different sellers both ended up named "Nia Couture"). The old
        # comment here claimed the index prevented duplicates, but nothing
        # in the code actually did that — this loop is the real fix.
        while True:
            name = f"{random.choice(name_roots)} {random.choice(name_suffixes)}"
            if name not in used_names:
                used_names.add(name)
                break

        country = random.choices(countries, weights=country_weights, k=1)[0]
        category = random.choice(categories)
        tier = random.choices(tier_names, weights=tier_weights, k=1)[0]

        # join_date: random day sometime in the last 730 days (24 months).
        # timedelta lets us subtract a random number of days from "today".
        days_ago = random.randint(30, 730)
        join_date = today - timedelta(days=days_ago)

        rows.append({
            "seller_id": f"SEL{i:04d}",   # e.g. SEL0001, SEL0002...
            "seller_name": name,
            "country": country,
            "category": category,
            "commission_tier": tier,
            "commission_rate": tier_rates[tier],
            "join_date": join_date,
            "status": "Active" if random.random() > 0.05 else "Inactive",
            # ^ 5% of sellers are churned/inactive — realistic attrition
        })

    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# STEP 2 — Build the SELLER_PAYOUTS table (a fact table)
# ---------------------------------------------------------------------------
# This records WHAT HAPPENED financially, month by month, per seller:
# how much they sold, how much commission Losode took, and what got paid out.
# This is the table that answers "how much revenue did Losode make in March?"

def generate_payouts(sellers_df, months_back=12):
    """
    For every seller, generate one row per month since they joined
    (capped at `months_back` months), containing:
    - gross_sales_usd: total value of orders for that seller that month
    - commission_amount_usd: Losode's cut (gross_sales * commission_rate)
    - net_payout_usd: what the seller actually receives (gross - commission)
    - payout_date: a few days after month-end (real payouts always lag —
      you don't get paid the instant a sale happens)
    - payout_status: most months are "Paid", but the most recent month
      is usually still "Pending" (hasn't been processed yet)
    """

    rows = []
    payout_id_counter = 1

    # today.replace(day=1) gives us the first day of the CURRENT month,
    # which we use as our anchor point to count backwards from.
    current_month_start = date.today().replace(day=1)

    for _, seller in sellers_df.iterrows():
        # Each seller has a "base" monthly sales level — some sellers are
        # naturally bigger than others. lognormal gives us realistic
        # skew (many small sellers, a few big ones) rather than a flat
        # random range, which is closer to how real marketplace sales
        # are distributed.
        base_monthly_sales = np.random.lognormal(mean=7.5, sigma=0.8)
        # mean=7.5 on a log scale centers this around ~$1,800/month,
        # with a long tail toward bigger sellers.

        # How many months of history does this seller have? Capped so we
        # don't generate payouts before they joined Losode.
        months_active = min(
            months_back,
            (date.today().year - seller["join_date"].year) * 12
            + (date.today().month - seller["join_date"].month)
        )
        months_active = max(months_active, 1)  # at least 1 month

        for m in range(months_active, 0, -1):
            # Walk backwards from `m` months ago up to last month.
            # This little date-math trick moves back by whole months
            # without overshooting into a nonexistent day (e.g. Feb 30).
            year = current_month_start.year
            month = current_month_start.month - m
            while month <= 0:
                month += 12
                year -= 1
            period_start = date(year, month, 1)
            period_label = period_start.strftime("%Y-%m")

            # Add growth trend + seasonality + random noise, so sales
            # aren't flat — they grow slightly over time, spike in
            # November/December (holiday fashion shopping), and vary
            # randomly month to month like real sales do.
            months_since_join = months_active - m
            growth_factor = 1 + (months_since_join * 0.03)  # ~3%/month growth

            seasonality = 1.4 if period_start.month in (11, 12) else 1.0
            noise = np.random.normal(loc=1.0, scale=0.15)  # +/-15% randomness
            noise = max(noise, 0.3)  # floor so sales never go negative

            gross_sales = round(
                base_monthly_sales * growth_factor * seasonality * noise, 2
            )

            commission_rate = seller["commission_rate"]
            commission_amount = round(gross_sales * commission_rate, 2)
            net_payout = round(gross_sales - commission_amount, 2)

            # Payouts process a few days after month-end — 5 to 12 days
            # is a realistic settlement window.
            next_month = (period_start.month % 12) + 1
            next_month_year = period_start.year + (1 if next_month == 1 else 0)
            month_end = date(next_month_year, next_month, 1) - timedelta(days=1)
            payout_date = month_end + timedelta(days=random.randint(5, 12))

            # The most recent month is still "Pending" — hasn't been
            # processed yet. Everything older is "Paid".
            is_most_recent_month = (m == 1)
            status = "Pending" if is_most_recent_month else "Paid"

            rows.append({
                "payout_id": f"PAY{payout_id_counter:05d}",
                "seller_id": seller["seller_id"],
                "period": period_label,
                "gross_sales_usd": gross_sales,
                "commission_rate": commission_rate,
                "commission_amount_usd": commission_amount,
                "net_payout_usd": net_payout,
                "payout_date": payout_date,
                "payout_status": status,
            })
            payout_id_counter += 1

    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# STEP 3 — Build the LOGISTICS_COSTS table (another fact table)
# ---------------------------------------------------------------------------
# This is deliberately DERIVED from seller_payouts, not generated
# independently. Each seller-month's gross_sales gets converted into an
# implied number of orders, and each order gets its own shipment record.
# This is what makes the three tables reconcile with each other — exactly
# what you'd want to be true of a real database.

def generate_logistics(payouts_df, assumed_aov=65):
    """
    For every seller-month row in payouts_df, estimate how many individual
    orders that gross_sales figure represents (using an assumed average
    order value), then generate one shipment record per order.

    assumed_aov=65 matches the real-world stat mentioned in Losode's own
    interviews — average online fashion transaction size in Africa is
    reported as ~$65. Reusing a real, sourced number here (rather than
    inventing one) keeps the synthetic data grounded in something true.
    """

    carriers = ["DHL", "GIG Logistics", "Kwik Delivery", "FedEx", "Local Dispatch"]

    # Domestic vs international shipping cost bands. International is more
    # expensive and has more variance — matches Losode's real footprint of
    # local African buyers vs a global buyer base (220 countries).
    shipping_bands = {
        "domestic":       {"weight": 0.65, "cost_range": (4, 12),  "days_range": (1, 4)},
        "regional_africa":{"weight": 0.20, "cost_range": (12, 28), "days_range": (3, 8)},
        "international":  {"weight": 0.15, "cost_range": (25, 60), "days_range": (5, 14)},
    }
    band_names = list(shipping_bands.keys())
    band_weights = [shipping_bands[b]["weight"] for b in band_names]

    rows = []
    shipment_id_counter = 1

    for _, payout in payouts_df.iterrows():
        # Implied order count: gross sales divided by average order value,
        # with a little random noise so it's not a perfectly round number.
        implied_orders = max(1, round(
            (payout["gross_sales_usd"] / assumed_aov) * np.random.normal(1.0, 0.1)
        ))

        for _ in range(implied_orders):
            band_name = random.choices(band_names, weights=band_weights, k=1)[0]
            band = shipping_bands[band_name]

            cost = round(random.uniform(*band["cost_range"]), 2)
            delivery_days = random.randint(*band["days_range"])
            carrier = random.choice(carriers)

            # Spread shipment dates randomly across the month the payout
            # period represents, so shipments aren't all on one day.
            period_start = date.fromisoformat(payout["period"] + "-01")
            # Roughly 28 days to stay safe across all months (Feb included).
            ship_day_offset = random.randint(0, 27)
            ship_date = period_start + timedelta(days=ship_day_offset)

            rows.append({
                "shipment_id": f"SHIP{shipment_id_counter:06d}",
                "seller_id": payout["seller_id"],
                "period": payout["period"],
                "ship_date": ship_date,
                "destination_type": band_name,
                "carrier": carrier,
                "shipping_cost_usd": cost,
                "delivery_days": delivery_days,
            })
            shipment_id_counter += 1

    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# STEP 4 — Run everything and save to CSV
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("Generating sellers...")
    sellers_df = generate_sellers(n_sellers=40)
    sellers_df.to_csv("sellers.csv", index=False)
    print(f"  -> {len(sellers_df)} sellers saved to sellers.csv")

    print("Generating seller payouts...")
    payouts_df = generate_payouts(sellers_df, months_back=12)
    payouts_df.to_csv("seller_payouts.csv", index=False)
    print(f"  -> {len(payouts_df)} payout rows saved to seller_payouts.csv")

    print("Generating logistics costs...")
    logistics_df = generate_logistics(payouts_df, assumed_aov=65)
    logistics_df.to_csv("logistics_costs.csv", index=False)
    print(f"  -> {len(logistics_df)} shipment rows saved to logistics_costs.csv")

    # Quick sanity check: does the data reconcile the way it should?
    total_gmv = payouts_df["gross_sales_usd"].sum()
    total_commission = payouts_df["commission_amount_usd"].sum()
    total_net_payout = payouts_df["net_payout_usd"].sum()
    total_shipments = len(logistics_df)
    total_shipping_cost = logistics_df["shipping_cost_usd"].sum()

    print("\n--- Sanity check ---")
    print(f"Total GMV (all sellers, all months):     ${total_gmv:,.2f}")
    print(f"Total commission (Losode's revenue):     ${total_commission:,.2f}")
    print(f"Total net payouts (to sellers):           ${total_net_payout:,.2f}")
    print(f"Implied take rate:                        {total_commission/total_gmv:.1%}")
    print(f"Total shipments generated:                {total_shipments:,}")
    print(f"Total shipping cost:                      ${total_shipping_cost:,.2f}")
    print(f"GMV + commission check (should equal GMV): "
          f"${total_net_payout + total_commission:,.2f} vs ${total_gmv:,.2f}")
