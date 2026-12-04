{# SILVER sales orders, rejected rows: every bronze row that breaks at least
   one rule, with its ORIGINAL raw values, the rule(s) and the reason(s).
   Rules: see intermediate/int_sales_orders_checked.sql.

   INCREMENTAL (merge on reject_key).
   reject_key = '<order_id> / <line_no> | <rule_id(s)> | <copy no>':
   the cleaned key of the row ('(blank)' for a missing part), the failed rule(s), and a
   copy number that tells apart several rejected rows with the same key and rules.
   Each run writes only:
     - new rejected rows                                   -> inserted
     - rejected rows whose values or reason changed, or
       that are rejected again after being fixed           -> updated (is_deleted = 'N')
     - current rejected rows that are no longer rejected
       (fixed or removed at source)                         -> is_deleted = 'Y'
   Unchanged rows are skipped. loaded_at is not compared (bronze is reloaded every run).
   Count only is_deleted = 'N' rows to get the rows rejected by the latest data.
   inserted_at is never overwritten (merge_exclude_columns). First run / --full-refresh loads every row. #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='reject_key',
    merge_exclude_columns=['inserted_at']
) }}

{% set business_cols = ['order_id', 'line_no', 'distributor_id', 'sku_id', 'order_date', 'ship_date',
                        'qty', 'unit_price', 'discount_pct', 'rule_id', 'reject_reason'] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with checked as (
    select
        src_order_id        as order_id,
        src_line_no         as line_no,
        src_distributor_id  as distributor_id,
        src_sku_id          as sku_id,
        src_order_date      as order_date,
        src_ship_date       as ship_date,
        src_qty             as qty,
        src_unit_price      as unit_price,
        src_discount_pct    as discount_pct,
        rule_id,
        reject_reason,
        loaded_at,
        nvl(order_id, '(blank)') || ' / ' || nvl(to_char(line_no), '(blank)')   as source_key
    from {{ ref('int_sales_orders_checked') }}
    where rule_id is not null
),

src as (
    select
        c.order_id,
        c.line_no,
        c.distributor_id,
        c.sku_id,
        c.order_date,
        c.ship_date,
        c.qty,
        c.unit_price,
        c.discount_pct,
        c.rule_id,
        c.reject_reason,
        c.loaded_at,
        c.source_key || ' | ' || c.rule_id || ' | ' || row_number() over (
            partition by c.source_key, c.rule_id
            order by c.order_id, c.line_no, c.distributor_id, c.sku_id, c.order_date, c.ship_date,
                     c.qty, c.unit_price, c.discount_pct
        )                   as reject_key
    from checked c
)

{% if is_incremental() %}

, tgt as (
    select * from {{ this }}
)

-- new, changed, or rejected again
select
    {% for col in business_cols %}src.{{ col }}, {% endfor %}
    src.loaded_at,
    case when tgt.reject_key is null or tgt.is_deleted = 'Y'
         then {{ now_ts }} else tgt.rejected_at end   as rejected_at,
    src.reject_key,
    'N'                                       as is_deleted,
    coalesce(tgt.inserted_at, {{ now_ts }})   as inserted_at,
    {{ now_ts }}                              as updated_at
from src
left join tgt
    on tgt.reject_key = src.reject_key
where tgt.reject_key is null
   or tgt.is_deleted = 'Y'
   or {{ is_changed(business_cols, 'src', 'tgt') }}

union all

-- current rejected rows that are no longer rejected -> soft delete
select
    {% for col in business_cols %}tgt.{{ col }}, {% endfor %}
    tgt.loaded_at,
    tgt.rejected_at,
    tgt.reject_key,
    'Y'                                       as is_deleted,
    tgt.inserted_at,
    {{ now_ts }}                              as updated_at
from tgt
where tgt.is_deleted = 'N'
  and not exists (select 1 from src where src.reject_key = tgt.reject_key)

{% else %}

select
    {% for col in business_cols %}src.{{ col }}, {% endfor %}
    src.loaded_at,
    {{ now_ts }}   as rejected_at,
    src.reject_key,
    'N'            as is_deleted,
    {{ now_ts }}   as inserted_at,
    {{ now_ts }}   as updated_at
from src

{% endif %}
