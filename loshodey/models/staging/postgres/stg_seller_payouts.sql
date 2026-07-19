with source as (

    select * from {{ source('loshodey', 'raw_seller_payouts') }}

),

renamed as (

    select
        payout_id,
        seller_id,
        period,
        gross_sales_usd,
        commission_rate as payout_commission_rate,
        commission_amount_usd,
        net_payout_usd,
        payout_date,
        payout_status

    from source

)

select * from renamed
