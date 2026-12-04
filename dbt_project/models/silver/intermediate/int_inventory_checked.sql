{# SILVER inventory, checked: EVERY bronze row (nothing dropped), with cleaned
   values, the original raw values (src_*), and the rules the row breaks.
   rule_id / reject_reason are NULL when the row is good; otherwise every
   failing rule is listed, e.g. 'R006; R010'.
     R000  key (warehouse_id, batch_id, snapshot_date) is missing
     R006  SKU not in slv_products
     R007  duplicate key - extra copy (the first copy by loaded_at desc is kept)
     R010  qty_on_hand negative (or missing)
     R012  batch not in slv_production_batches (rejected or unknown batch)
   slv_inventory keeps the good rows, slv_inventory_rejected the others.
   No WITH clause: dbt injects ephemeral models as a CTE and Oracle does not
   accept a WITH nested inside it (ORA-32034), so subqueries are used. #}

select
    f.src_warehouse_id,
    f.src_sku_id,
    f.src_batch_id,
    f.src_snapshot_date,
    f.src_qty_on_hand,
    f.warehouse_id,
    f.sku_id,
    f.batch_id,
    f.snapshot_date,
    f.qty_on_hand,
    f.loaded_at,
    substr(
           case when f.f_r000 = 1 then '; R000' end
        || case when f.f_r006 = 1 then '; R006' end
        || case when f.f_r007 = 1 then '; R007' end
        || case when f.f_r010 = 1 then '; R010' end
        || case when f.f_r012 = 1 then '; R012' end
    , 3) as rule_id,
    substr(
           case when f.f_r000 = 1 then '; Missing key' end
        || case when f.f_r006 = 1 then '; SKU ' || nvl(f.sku_id, '(blank)') || ' is not in the product master' end
        || case when f.f_r007 = 1 then '; Duplicate of warehouse ' || f.warehouse_id || ' / batch ' || f.batch_id
                                       || ' / snapshot ' || to_char(f.snapshot_date, 'YYYY-MM-DD')
                                       || ' (extra copy, first copy kept)' end
        || case when f.f_r010 = 1 then '; Quantity on hand is negative or missing ('
                                       || nvl(to_char(f.qty_on_hand), 'blank') || ')' end
        || case when f.f_r012 = 1 then '; Batch ' || f.batch_id
                                       || ' was rejected or is unknown, so its stock cannot be trusted' end
    , 3) as reject_reason
from (
    select
        s.*,
        case when s.warehouse_id is null or s.batch_id is null or s.snapshot_date is null
             then 1 else 0 end                                            as f_r000,
        case when p.sku_id is null then 1 else 0 end                      as f_r006,
        case when s.warehouse_id is not null and s.batch_id is not null and s.snapshot_date is not null
              and row_number() over (
                      partition by s.warehouse_id, s.batch_id, s.snapshot_date
                      order by s.loaded_at desc, s.src_sku_id, s.src_qty_on_hand
                  ) > 1
             then 1 else 0 end                                            as f_r007,
        case when s.qty_on_hand is null or s.qty_on_hand < 0
             then 1 else 0 end                                            as f_r010,
        case when s.batch_id is not null and pb.batch_id is null
             then 1 else 0 end                                            as f_r012
    from (
        select
            b.warehouse_id                      as src_warehouse_id,
            b.sku_id                            as src_sku_id,
            b.batch_id                          as src_batch_id,
            b.snapshot_date                     as src_snapshot_date,
            b.qty_on_hand                       as src_qty_on_hand,
            {{ clean_text('b.warehouse_id') }}  as warehouse_id,
            {{ clean_text('b.sku_id') }}        as sku_id,
            {{ clean_text('b.batch_id') }}      as batch_id,
            b.snapshot_date,
            b.qty_on_hand,
            b.loaded_at
        from {{ source('bronze', 'brz_inventory') }} b
    ) s
    left join (select distinct sku_id from {{ ref('slv_products') }} where is_deleted = 'N') p
        on p.sku_id = s.sku_id
    left join (select distinct batch_id from {{ ref('slv_production_batches') }} where is_deleted = 'N') pb
        on pb.batch_id = s.batch_id
) f
