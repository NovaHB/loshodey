with source as (

    select * from {{ source('loshodey', 'raw_shopify_orders') }}

),

renamed as (

    select
        order_number,
        product_title,
        vendor,
        quantity,
        price

    from source

)

select * from renamed
