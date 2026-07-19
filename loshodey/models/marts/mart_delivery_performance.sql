with logistics as (
    select * from {{ ref('int_seller_logistics') }}
),

by_carrier_destination as (

    select
        carrier,
        destination_type,
        count(*) as shipment_count,
        avg(delivery_days) as avg_delivery_days,
        avg(shipping_cost_usd) as avg_shipping_cost,
        sum(shipping_cost_usd) as total_shipping_cost

    from logistics
    group by carrier, destination_type

)

select * from by_carrier_destination
order by carrier, destination_type
