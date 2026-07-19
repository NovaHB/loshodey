with order_lines as (
    select * from {{ ref('stg_shopify_order_lines') }}
),

orders as (
    select * from {{ ref('stg_shopify_orders') }}
),

sellers as (
    select * from {{ ref('stg_sellers') }}
),

payouts as (
    select * from {{ ref('stg_seller_payouts') }}
),

order_lines_with_order_info as (

    select
        ol.order_number,
        ol.product_title,
        ol.vendor,
        ol.quantity,
        ol.price,
        ol.price * ol.quantity as line_gmv,
        o.created_at,
        o.order_status,
        o.customer_email,
        format_timestamp('%Y-%m', o.created_at) as order_period

    from order_lines ol
    left join orders o
        on ol.order_number = o.order_number

),

with_seller as (

    select
        oli.*,
        s.seller_id,
        s.country,
        s.category,
        s.commission_tier,
        s.seller_commission_rate

    from order_lines_with_order_info oli
    left join sellers s
        on oli.vendor = s.seller_name

),

with_payout_rate as (

    select
        ws.*,
        p.payout_commission_rate

    from with_seller ws
    left join payouts p
        on ws.seller_id = p.seller_id
        and ws.order_period = p.period

),

final as (

    select
        order_number,
        product_title,
        vendor,
        seller_id,
        country,
        category,
        commission_tier,
        quantity,
        price,
        line_gmv,
        created_at,
        order_status,
        customer_email,
        order_period,
        coalesce(payout_commission_rate, seller_commission_rate) as effective_commission_rate,
        case
            when payout_commission_rate is not null then 'historical_payout'
            else 'current_rate_fallback'
        end as commission_rate_source,
        line_gmv * coalesce(payout_commission_rate, seller_commission_rate) as line_net_revenue

    from with_payout_rate

)

select * from final
