with orders as (
    select * from {{ ref('int_orders_with_sellers') }}
),

monthly as (

    select
        order_period,
        count(distinct order_number) as order_count,
        sum(line_gmv) as total_gmv,
        sum(line_net_revenue) as total_net_revenue,
        sum(line_net_revenue) / nullif(sum(line_gmv), 0) as take_rate

    from orders
    group by order_period

)

select * from monthly
order by order_period
