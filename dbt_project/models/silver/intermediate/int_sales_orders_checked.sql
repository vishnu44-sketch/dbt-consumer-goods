{# SILVER sales orders, checked: EVERY bronze row (nothing dropped), with
   cleaned values, the original raw values (src_*), and the rules the row
   breaks. rule_id / reject_reason are NULL when the row is good; otherwise
   every failing rule is listed, e.g. 'R001; R004'.
     R000  key (order_id, line_no) is missing
     R001  qty zero, negative (or missing)
     R003  ship_date before order_date (NULL ship_date = pending = good)
     R004  unit_price above the product's MRP (only checked when the SKU exists)
     R006  SKU not in slv_products
     R007  duplicate order line - extra copy (the first copy by loaded_at desc is kept)
     R011  distributor not in slv_distributors
   slv_sales_orders keeps the good rows, slv_sales_orders_rejected the others.
   No WITH clause: dbt injects ephemeral models as a CTE and Oracle does not
   accept a WITH nested inside it (ORA-32034), so subqueries are used. #}

select
    f.src_order_id,
    f.src_line_no,
    f.src_distributor_id,
    f.src_sku_id,
    f.src_order_date,
    f.src_ship_date,
    f.src_qty,
    f.src_unit_price,
    f.src_discount_pct,
    f.order_id,
    f.line_no,
    f.distributor_id,
    f.sku_id,
    f.order_date,
    f.ship_date,
    f.qty,
    f.unit_price,
    f.discount_pct,
    f.loaded_at,
    substr(
           case when f.f_r000 = 1 then '; R000' end
        || case when f.f_r001 = 1 then '; R001' end
        || case when f.f_r003 = 1 then '; R003' end
        || case when f.f_r004 = 1 then '; R004' end
        || case when f.f_r006 = 1 then '; R006' end
        || case when f.f_r007 = 1 then '; R007' end
        || case when f.f_r011 = 1 then '; R011' end
    , 3) as rule_id,
    substr(
           case when f.f_r000 = 1 then '; Missing key' end
        || case when f.f_r001 = 1 then '; Quantity must be greater than 0 ('
                                       || nvl(to_char(f.qty), 'blank') || ')' end
        || case when f.f_r003 = 1 then '; Ship date (' || to_char(f.ship_date, 'YYYY-MM-DD')
                                       || ') is before the order date ('
                                       || to_char(f.order_date, 'YYYY-MM-DD') || ')' end
        || case when f.f_r004 = 1 then '; Unit price (' || to_char(f.unit_price)
                                       || ') is above the product MRP (' || to_char(f.mrp) || ')' end
        || case when f.f_r006 = 1 then '; SKU ' || nvl(f.sku_id, '(blank)') || ' is not in the product master' end
        || case when f.f_r007 = 1 then '; Duplicate of order ' || f.order_id || ' line ' || to_char(f.line_no)
                                       || ' (extra copy, first copy kept)' end
        || case when f.f_r011 = 1 then '; Distributor ' || nvl(f.distributor_id, '(blank)')
                                       || ' is not in the distributor master' end
    , 3) as reject_reason
from (
    select
        s.*,
        p.mrp,
        case when s.order_id is null or s.line_no is null then 1 else 0 end      as f_r000,
        -- R001 (qty > 0) is switched off: rows with qty zero, negative or missing are NOT rejected.
        -- To switch it on again: delete the line "0 as f_r001," and remove the -- of the next line.
        -- case when s.qty is null or s.qty <= 0 then 1 else 0 end                   as f_r001,
        0                                                                         as f_r001,
        case when s.ship_date < s.order_date then 1 else 0 end                    as f_r003,
        case when p.sku_id is not null and s.unit_price > p.mrp then 1 else 0 end as f_r004,
        case when p.sku_id is null then 1 else 0 end                              as f_r006,
        case when s.order_id is not null and s.line_no is not null
              and row_number() over (
                      partition by s.order_id, s.line_no
                      order by s.loaded_at desc, s.src_distributor_id, s.src_sku_id, s.order_date,
                               s.ship_date, s.qty, s.unit_price, s.discount_pct
                  ) > 1
             then 1 else 0 end                                                    as f_r007,
        case when d.distributor_id is null then 1 else 0 end                      as f_r011
    from (
        select
            b.order_id                            as src_order_id,
            b.line_no                             as src_line_no,
            b.distributor_id                      as src_distributor_id,
            b.sku_id                              as src_sku_id,
            b.order_date                          as src_order_date,
            b.ship_date                           as src_ship_date,
            b.qty                                 as src_qty,
            b.unit_price                          as src_unit_price,
            b.discount_pct                        as src_discount_pct,
            {{ clean_text('b.order_id') }}        as order_id,
            b.line_no,
            {{ clean_text('b.distributor_id') }}  as distributor_id,
            {{ clean_text('b.sku_id') }}          as sku_id,
            b.order_date,
            b.ship_date,
            b.qty,
            b.unit_price,
            b.discount_pct,
            b.loaded_at
        from {{ source('bronze', 'brz_sales_orders') }} b
    ) s
    left join (select sku_id, max(mrp) as mrp from {{ ref('slv_products') }} where is_deleted = 'N' group by sku_id) p
        on p.sku_id = s.sku_id
    left join (select distinct distributor_id from {{ ref('slv_distributors') }} where is_deleted = 'N') d
        on d.distributor_id = s.distributor_id
) f
