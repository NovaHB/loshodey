with order_lines as (
    select * from {{ ref('int_orders_with_sellers') }}
),

quality as (

    select
        count(*) as total_line_items,
        countif(seller_id is not null) as matched_line_items,
        countif(seller_id is null) as unmatched_line_items,
        countif(seller_id is null) / count(*) as unmatched_rate

    from order_lines

)

select * from quality
