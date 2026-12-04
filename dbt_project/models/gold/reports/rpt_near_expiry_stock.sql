{# Dashboard: stock in the LATEST inventory snapshot that expires within
   var('near_expiry_days') days (0 = expires on the snapshot date).
   Already-expired stock (negative days) is not listed.
   Uses CURRENT rows only (is_deleted = 'N'); soft-deleted fact/dim rows are ignored.

   INCREMENTAL (merge on snapshot_date + warehouse_id + batch_id = the key of fct_inventory).
   Each run writes only:
     - new report rows                                  -> inserted
     - rows whose values changed (or that are back)     -> updated (is_deleted = 'N')
     - current rows no longer in the report (e.g. a
       newer snapshot arrived, or the stock was sold)   -> is_deleted = 'Y'
   Unchanged rows are skipped. The current report = the rows with is_deleted = 'N'
   (Power BI and other readers must use that filter). inserted_at is never
   overwritten (merge_exclude_columns). First run / --full-refresh loads every row. #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key=['snapshot_date', 'warehouse_id', 'batch_id'],
    merge_exclude_columns=['inserted_at']
) }}

{% set key_cols = ['snapshot_date', 'warehouse_id', 'batch_id'] %}
{% set columns = ['snapshot_date', 'warehouse_id', 'sku_id', 'product_name', 'category', 'batch_id',
                  'expiry_date', 'days_to_expiry', 'qty_on_hand', 'stock_value'] %}
{% set compare_cols = ['sku_id', 'product_name', 'category', 'expiry_date', 'days_to_expiry',
                       'qty_on_hand', 'stock_value'] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with latest as (
    select max(snapshot_date) as snapshot_date
    from {{ ref('fct_inventory') }}
    where is_deleted = 'N'
),

src as (
    select
        f.snapshot_date,
        f.warehouse_id,
        f.sku_id,
        p.product_name,
        p.category,
        f.batch_id,
        f.expiry_date,
        f.days_to_expiry,
        f.qty_on_hand,
        f.stock_value
    from {{ ref('fct_inventory') }} f
    join latest l
        on l.snapshot_date = f.snapshot_date
    join {{ ref('dim_product') }} p
        on p.sku_id = f.sku_id
       and p.is_deleted = 'N'
    where f.is_deleted = 'N'
      and f.days_to_expiry between 0 and {{ var("near_expiry_days") }}
)

{% if is_incremental() %}

, tgt as (
    select * from {{ this }}
)

-- new report rows, changed numbers, or rows that are back
select
    {% for col in columns %}src.{{ col }}, {% endfor %}
    'N'                                       as is_deleted,
    coalesce(tgt.inserted_at, {{ now_ts }})   as inserted_at,
    {{ now_ts }}                              as updated_at
from src
left join tgt
    on {% for k in key_cols %}{% if not loop.first %} and {% endif %}tgt.{{ k }} = src.{{ k }}{% endfor %}
where tgt.{{ key_cols[0] }} is null
   or tgt.is_deleted = 'Y'
   or {{ is_changed(compare_cols, 'src', 'tgt') }}

union all

-- current report rows that are no longer in the report -> soft delete
select
    {% for col in columns %}tgt.{{ col }}, {% endfor %}
    'Y'                                       as is_deleted,
    tgt.inserted_at,
    {{ now_ts }}                              as updated_at
from tgt
where tgt.is_deleted = 'N'
  and not exists (
      select 1 from src
      where {% for k in key_cols %}{% if not loop.first %} and {% endif %}src.{{ k }} = tgt.{{ k }}{% endfor %}
  )

{% else %}

select
    {% for col in columns %}src.{{ col }}, {% endfor %}
    'N'            as is_deleted,
    {{ now_ts }}   as inserted_at,
    {{ now_ts }}   as updated_at
from src

{% endif %}
