with source as (

    select * from {{ source('loshodey', 'raw_sellers') }}

),

renamed as (

    select
        seller_id,
        seller_name,
        country,
        category,
        commission_tier,
        commission_rate as seller_commission_rate,
        join_date,
        status as seller_status

    from source

)

select * from renamed
