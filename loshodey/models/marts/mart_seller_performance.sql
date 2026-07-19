with orders as (
    select * from {{ ref('int_orders_with_sellers') }}
),

by_seller as (

    select
        seller_id,
        vendor,
        country,
        category,
        commission_tier,
        count(distinct order_number) as order_count,
        sum(quantity) as units_sold,
        sum(line_gmv) as total_gmv,
        sum(line_net_revenue) as total_net_revenue,
        sum(line_gmv) / nullif(count(distinct order_number), 0) as aov

    from orders
    group by seller_id, vendor, country, category, commission_tier

)

select * from by_seller
order by total_gmv desc
