{# Dashboard: the end of the pipeline in one table - one row per final table
   (the 4 report tables and the 5 rejected tables) with its number of CURRENT
   rows (is_deleted = 'N': soft-deleted report rows and rejected rows that were
   fixed are not counted).
   It reads every final table, so its lineage shows the whole pipeline:
   BRONZE -> SILVER -> GOLD -> reports, and BRONZE -> rejected rows.

   INCREMENTAL (merge on table_name). Each run writes only:
     - new tables in the list                           -> inserted
     - tables whose row_count changed (or are back)     -> updated (is_deleted = 'N')
     - tables no longer in the list                     -> is_deleted = 'Y'
   Unchanged rows are skipped. Readers must filter is_deleted = 'N'.
   inserted_at is never overwritten (merge_exclude_columns). #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='table_name',
    merge_exclude_columns=['inserted_at']
) }}

{% set key_cols = ['table_name'] %}
{% set columns = ['table_type', 'table_name', 'row_count'] %}
{% set compare_cols = ['table_type', 'row_count'] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with src as (
    select 'Report' as table_type, 'RPT_MONTHLY_SALES' as table_name, count(*) as row_count
    from {{ ref('rpt_monthly_sales') }} where is_deleted = 'N'
    union all
    select 'Report', 'RPT_PRODUCTION_YIELD', count(*)
    from {{ ref('rpt_production_yield') }} where is_deleted = 'N'
    union all
    select 'Report', 'RPT_NEAR_EXPIRY_STOCK', count(*)
    from {{ ref('rpt_near_expiry_stock') }} where is_deleted = 'N'
    union all
    select 'Report', 'RPT_TOP_PRODUCTS', count(*)
    from {{ ref('rpt_top_products') }} where is_deleted = 'N'
    union all
    select 'Rejected rows', 'SLV_PRODUCTS_REJECTED', count(*)
    from {{ ref('slv_products_rejected') }} where is_deleted = 'N'
    union all
    select 'Rejected rows', 'SLV_DISTRIBUTORS_REJECTED', count(*)
    from {{ ref('slv_distributors_rejected') }} where is_deleted = 'N'
    union all
    select 'Rejected rows', 'SLV_PRODUCTION_BATCHES_REJECTED', count(*)
    from {{ ref('slv_production_batches_rejected') }} where is_deleted = 'N'
    union all
    select 'Rejected rows', 'SLV_INVENTORY_REJECTED', count(*)
    from {{ ref('slv_inventory_rejected') }} where is_deleted = 'N'
    union all
    select 'Rejected rows', 'SLV_SALES_ORDERS_REJECTED', count(*)
    from {{ ref('slv_sales_orders_rejected') }} where is_deleted = 'N'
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
