{# Dashboard: production yield per month of manufacture, plant and category.
   Uses CURRENT rows only (is_deleted = 'N'); soft-deleted fact/dim rows are ignored.
   A missing plant or category is shown as 'Unknown' (the grain must never be NULL).

   INCREMENTAL (merge on year_month + plant_id + category). Each run writes only:
     - new report rows                                  -> inserted
     - rows whose numbers changed (or that are back)    -> updated (is_deleted = 'N')
     - current rows no longer in the report             -> is_deleted = 'Y'
   Unchanged rows are skipped. The current report = the rows with is_deleted = 'N'
   (Power BI and other readers must use that filter). inserted_at is never
   overwritten (merge_exclude_columns). First run / --full-refresh loads every row. #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key=['year_month', 'plant_id', 'category'],
    merge_exclude_columns=['inserted_at']
) }}

{% set key_cols = ['year_month', 'plant_id', 'category'] %}
{% set compare_cols = ['batches', 'qty_produced', 'qty_rejected', 'rejection_pct', 'yield_pct'] %}
{% set columns = key_cols + compare_cols %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with src as (
    select
        dd.year_month,
        nvl(f.plant_id, 'Unknown')   as plant_id,
        nvl(p.category, 'Unknown')   as category,
        count(*)                     as batches,
        sum(f.qty_produced)          as qty_produced,
        sum(f.qty_rejected)          as qty_rejected,
        {{ pct('sum(f.qty_rejected)', 'sum(f.qty_produced)') }}                       as rejection_pct,
        {{ pct('sum(f.qty_produced) - sum(f.qty_rejected)', 'sum(f.qty_produced)') }} as yield_pct
    from {{ ref('fct_production') }} f
    join {{ ref('dim_date') }} dd
        on dd.date_key = f.mfg_date_key
    join {{ ref('dim_product') }} p
        on p.sku_id = f.sku_id
       and p.is_deleted = 'N'
    where f.is_deleted = 'N'
    group by dd.year_month, nvl(f.plant_id, 'Unknown'), nvl(p.category, 'Unknown')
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
