with logistics as (
    select * from {{ ref('stg_logistics_costs') }}
),

sellers as (
    select * from {{ ref('stg_sellers') }}
),

final as (

    select
        l.shipment_id,
        l.seller_id,
        s.seller_name,
        s.country,
        s.category,
        s.commission_tier,
        l.period,
        l.ship_date,
        l.destination_type,
        l.carrier,
        l.shipping_cost_usd,
        l.delivery_days

    from logistics l
    left join sellers s
        on l.seller_id = s.seller_id

)

select * from final
