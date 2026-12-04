{# CHECKED products (ephemeral, never stored): EVERY bronze row, nothing dropped.
   - raw_*      : the values exactly as they arrived in BRONZE (for slv_products_rejected)
   - clean cols : trimmed (blank -> NULL), is_active repaired to Y/N (R009 is repaired, not rejected)
   - rule_id / reject_reason : every failing check joined with '; ', NULL when the row is good
       R000  sku_id is missing
       R007  extra copy of a duplicate sku_id (the first copy, ordered like before, is kept) #}

select
    c.*,
    rtrim(
           case when c.sku_id is null then 'R000; ' end
        || case when c.sku_id is not null and c.dup_row_num > 1 then 'R007; ' end
    , '; ')                                                                 as rule_id,
    rtrim(
           case when c.sku_id is null then 'Missing key - sku_id is blank; ' end
        || case when c.sku_id is not null and c.dup_row_num > 1
                then 'Duplicate SKU - this SKU appears more than once; ' end
    , '; ')                                                                 as reject_reason
from (
    select
        {{ clean_text('t.sku_id') }}                                        as sku_id,
        {{ clean_text('t.product_name') }}                                  as product_name,
        {{ clean_text('t.category') }}                                      as category,
        {{ clean_text('t.pack_size') }}                                     as pack_size,
        t.mrp,
        t.shelf_life_days,
        {{ yes_no("upper(trim(t.is_active)) in ('Y', 'YES', 'ACTIVE')") }}  as is_active,
        t.loaded_at,
        t.sku_id                                                            as raw_sku_id,
        t.product_name                                                      as raw_product_name,
        t.category                                                          as raw_category,
        t.pack_size                                                         as raw_pack_size,
        t.mrp                                                               as raw_mrp,
        t.shelf_life_days                                                   as raw_shelf_life_days,
        t.is_active                                                         as raw_is_active,
        row_number() over (
            partition by trim(t.sku_id)
            order by t.loaded_at desc, t.product_name, t.category, t.pack_size,
                     t.mrp, t.shelf_life_days, t.is_active
        )                                                                   as dup_row_num
    from {{ source('bronze', 'brz_products') }} t
) c
