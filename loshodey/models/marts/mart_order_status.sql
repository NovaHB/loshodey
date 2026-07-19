with orders as (
    select * from {{ ref('stg_shopify_orders') }}
),

by_status as (

    select
        order_status,
        count(*) as order_count

    from orders
    group by order_status

)

select * from by_status
order by order_count desc
