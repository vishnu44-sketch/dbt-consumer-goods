{# CHECKED production batches (ephemeral, never stored): EVERY bronze row, nothing dropped.
   - raw_*      : the values exactly as they arrived in BRONZE (for slv_production_batches_rejected)
   - clean cols : text trimmed (blank -> NULL)
   - rule_id / reject_reason : every failing check joined with '; ', NULL when the row is good
       R000  batch_id is missing
       R002  expiry_date is not after mfg_date (also when either date is missing)
       R005  qty_rejected is greater than qty_produced (also when either quantity is missing)
       R006  sku_id is not in slv_products
       R007  extra copy of a duplicate batch_id (the first copy, ordered like before, is kept) #}

select
    c.*,
    rtrim(
           case when c.batch_id is null then 'R000; ' end
        || case when not (c.expiry_date > c.mfg_date) or c.expiry_date is null or c.mfg_date is null
                then 'R002; ' end
        || case when not (c.qty_rejected <= c.qty_produced) or c.qty_rejected is null or c.qty_produced is null
                then 'R005; ' end
        || case when c.product_sku_id is null then 'R006; ' end
        || case when c.batch_id is not null and c.dup_row_num > 1 then 'R007; ' end
    , '; ')                                                                 as rule_id,
    rtrim(
           case when c.batch_id is null then 'Missing key - batch_id is blank; ' end
        || case when not (c.expiry_date > c.mfg_date) or c.expiry_date is null or c.mfg_date is null
                then 'Expiry date must be after the manufacturing date; ' end
        || case when not (c.qty_rejected <= c.qty_produced) or c.qty_rejected is null or c.qty_produced is null
                then 'Rejected quantity is greater than the quantity produced; ' end
        || case when c.product_sku_id is null
                then 'SKU ' || nvl(c.sku_id, '(blank)') || ' is not in the product master; ' end
        || case when c.batch_id is not null and c.dup_row_num > 1
                then 'Duplicate batch - this batch_id appears more than once; ' end
    , '; ')                                                                 as reject_reason
from (
    select
        {{ clean_text('t.batch_id') }}                                      as batch_id,
        {{ clean_text('t.plant_id') }}                                      as plant_id,
        {{ clean_text('t.sku_id') }}                                        as sku_id,
        t.mfg_date,
        t.expiry_date,
        t.qty_produced,
        t.qty_rejected,
        t.loaded_at,
        t.batch_id                                                          as raw_batch_id,
        t.plant_id                                                          as raw_plant_id,
        t.sku_id                                                            as raw_sku_id,
        t.mfg_date                                                          as raw_mfg_date,
        t.expiry_date                                                       as raw_expiry_date,
        t.qty_produced                                                      as raw_qty_produced,
        t.qty_rejected                                                      as raw_qty_rejected,
        p.sku_id                                                            as product_sku_id,
        row_number() over (
            partition by trim(t.batch_id)
            order by t.loaded_at desc, t.mfg_date, t.expiry_date, t.qty_produced, t.qty_rejected
        )                                                                   as dup_row_num
    from {{ source('bronze', 'brz_production_batches') }} t
    left join (select sku_id from {{ ref('slv_products') }} where is_deleted = 'N') p   -- current products only; sku_id is unique: no fan-out
        on p.sku_id = {{ clean_text('t.sku_id') }}
) c
