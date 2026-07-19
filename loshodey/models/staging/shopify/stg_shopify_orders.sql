with source as (

    select * from {{ source('loshodey', 'raw_shopify_orders') }}

),

renamed as (

    select distinct
        order_number,
        created_at,
        financial_status as order_status,
        customer_email,
        customer_first_name,
        customer_last_name,
        total_price,
        currency

    from source

)

select * from renamed
