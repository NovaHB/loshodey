with source as (

    select * from {{ source('loshodey', 'raw_logistics_costs') }}

),

renamed as (

    select
        shipment_id,
        seller_id,
        period,
        ship_date,
        destination_type,
        carrier,
        shipping_cost_usd,
        delivery_days

    from source

)

select * from renamed
