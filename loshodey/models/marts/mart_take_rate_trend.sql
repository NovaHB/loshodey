with orders as (
    select * from {{ ref('int_orders_with_sellers') }}
),

by_tier as (

    select
        order_period,
        commission_tier,
        count(distinct order_number) as order_count,
        sum(line_gmv) as total_gmv,
        sum(line_net_revenue) as total_net_revenue,
        sum(line_net_revenue) / nullif(sum(line_gmv), 0) as take_rate

    from orders
    group by order_period, commission_tier

)

select * from by_tier
order by order_period, commission_tier
