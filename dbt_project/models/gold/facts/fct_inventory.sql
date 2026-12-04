{# GOLD inventory fact. One row per warehouse + SKU + batch + snapshot date.
   expiry_date comes from the current production batch (NULL if the batch is
   unknown or deleted); stock_value uses the product's MRP.

   A row is CURRENT (is_deleted = 'N') only when its silver row and its
   product are current; otherwise it is kept with is_deleted = 'Y'.

   INCREMENTAL (merge on warehouse_id + batch_id + snapshot_date, the silver
   de-duplication key). Each run writes only new rows, changed rows (any
   column or is_deleted) and current rows that are no longer in silver
   (-> is_deleted = 'Y'). Unchanged rows are skipped.
   inserted_at is never overwritten (merge_exclude_columns). #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key=['warehouse_id', 'batch_id', 'snapshot_date'],
    merge_exclude_columns=['inserted_at']
) }}

{% set key_cols = ['warehouse_id', 'batch_id', 'snapshot_date'] %}
{% set business_cols = ['sku_id', 'snapshot_date_key', 'qty_on_hand', 'expiry_date', 'days_to_expiry', 'stock_value'] %}
{% set all_cols = ['warehouse_id', 'sku_id', 'batch_id', 'snapshot_date'] + business_cols[1:] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with src as (
    select
        i.warehouse_id,
        i.sku_id,
        i.batch_id,
        i.snapshot_date,
        to_number(to_char(i.snapshot_date, 'YYYYMMDD'))      as snapshot_date_key,
        i.qty_on_hand,
        b.expiry_date,
        trunc(b.expiry_date) - trunc(i.snapshot_date)        as days_to_expiry,
        i.qty_on_hand * p.mrp                                as stock_value,
        {{ yes_no("i.is_deleted = 'Y' or p.is_deleted = 'Y'") }} as is_deleted
    from {{ ref('slv_inventory') }} i
    join {{ ref('dim_product') }} p
        on p.sku_id = i.sku_id
    left join {{ ref('slv_production_batches') }} b
        on b.batch_id = i.batch_id
       and b.is_deleted = 'N'
)

{% if is_incremental() %}

, tgt as (
    select * from {{ this }}
)

-- new or changed rows
select
    {% for col in all_cols %}src.{{ col }}, {% endfor %}
    src.is_deleted,
    coalesce(tgt.inserted_at, {{ now_ts }})   as inserted_at,
    {{ now_ts }}                              as updated_at
from src
left join tgt
    on tgt.warehouse_id = src.warehouse_id
   and tgt.batch_id = src.batch_id
   and tgt.snapshot_date = src.snapshot_date
where tgt.warehouse_id is null
   or {{ is_changed(business_cols + ['is_deleted'], 'src', 'tgt') }}

union all

-- current rows that disappeared from silver -> soft delete
select
    {% for col in all_cols %}tgt.{{ col }}, {% endfor %}
    'Y'                                       as is_deleted,
    tgt.inserted_at,
    {{ now_ts }}                              as updated_at
from tgt
where tgt.is_deleted = 'N'
  and not exists (
      select 1 from src
      where src.warehouse_id = tgt.warehouse_id
        and src.batch_id = tgt.batch_id
        and src.snapshot_date = tgt.snapshot_date
  )

{% else %}

select
    src.*,
    {{ now_ts }}   as inserted_at,
    {{ now_ts }}   as updated_at
from src

{% endif %}
