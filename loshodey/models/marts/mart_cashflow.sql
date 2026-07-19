with payouts as (
    select * from {{ ref('stg_seller_payouts') }}
),

logistics as (
    select
        seller_id,
        period,
        sum(shipping_cost_usd) as total_shipping_cost,
        count(*) as shipment_count
    from {{ ref('int_seller_logistics') }}
    group by seller_id, period
),

combined as (

    select
        p.seller_id,
        p.period,
        p.gross_sales_usd,
        p.commission_amount_usd as net_revenue,
        p.net_payout_usd,
        p.payout_status,
        coalesce(l.total_shipping_cost, 0) as total_shipping_cost,
        coalesce(l.shipment_count, 0) as shipment_count,
        p.commission_amount_usd - coalesce(l.total_shipping_cost, 0) as gross_profit,
        coalesce(l.total_shipping_cost, 0) / nullif(p.commission_amount_usd, 0) as shipping_pct_of_revenue

    from payouts p
    left join logistics l
        on p.seller_id = l.seller_id
        and p.period = l.period

)

select * from combined
order by period, seller_id
