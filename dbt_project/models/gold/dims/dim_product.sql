{# GOLD product dimension. One row per product (SKU). Cleaning and
   de-duplication happen in silver.

   INCREMENTAL (merge on sku_id). Each run writes only:
     - new SKUs                                   -> inserted
     - SKUs whose columns or is_deleted changed   -> updated
     - current SKUs that are no longer in silver  -> is_deleted = 'Y'
   Unchanged SKUs are skipped. inserted_at is never overwritten
   (merge_exclude_columns). First run / --full-refresh loads every row. #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='sku_id',
    merge_exclude_columns=['inserted_at']
) }}

{% set key_cols = ['sku_id'] %}
{% set business_cols = ['product_name', 'category', 'pack_size', 'mrp', 'shelf_life_days', 'is_active'] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with src as (
    select
        sku_id,
        product_name,
        category,
        pack_size,
        mrp,
        shelf_life_days,
        is_active,
        is_deleted
    from {{ ref('slv_products') }}
)

{% if is_incremental() %}

, tgt as (
    select * from {{ this }}
)

-- new or changed rows
select
    {% for col in key_cols + business_cols %}src.{{ col }}, {% endfor %}
    src.is_deleted,
    coalesce(tgt.inserted_at, {{ now_ts }})   as inserted_at,
    {{ now_ts }}                              as updated_at
from src
left join tgt
    on tgt.sku_id = src.sku_id
where tgt.sku_id is null
   or {{ is_changed(business_cols + ['is_deleted'], 'src', 'tgt') }}

union all

-- current rows that disappeared from silver -> soft delete
select
    {% for col in key_cols + business_cols %}tgt.{{ col }}, {% endfor %}
    'Y'                                       as is_deleted,
    tgt.inserted_at,
    {{ now_ts }}                              as updated_at
from tgt
where tgt.is_deleted = 'N'
  and not exists (select 1 from src where src.sku_id = tgt.sku_id)

{% else %}

select
    src.*,
    {{ now_ts }}   as inserted_at,
    {{ now_ts }}   as updated_at
from src

{% endif %}
