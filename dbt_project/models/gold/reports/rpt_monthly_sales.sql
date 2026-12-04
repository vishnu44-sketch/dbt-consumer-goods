{# Dashboard: sales per month, region and product category (shipped + pending).
   Uses CURRENT rows only (is_deleted = 'N'); soft-deleted fact/dim rows are ignored.
   A missing region or category is shown as 'Unknown' (the grain must never be NULL).

   INCREMENTAL (merge on year_month + region + category). Each run writes only:
     - new report rows                                  -> inserted
     - rows whose numbers changed (or that are back)    -> updated (is_deleted = 'N')
     - current rows no longer in the report             -> is_deleted = 'Y'
   Unchanged rows are skipped. The current report = the rows with is_deleted = 'N'
   (Power BI and other readers must use that filter). inserted_at is never
   overwritten (merge_exclude_columns). First run / --full-refresh loads every row. #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key=['year_month', 'region', 'category'],
    merge_exclude_columns=['inserted_at']
) }}

{% set key_cols = ['year_month', 'region', 'category'] %}
{% set compare_cols = ['order_count', 'units', 'gross_sales', 'net_sales'] %}
{% set columns = key_cols + compare_cols %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with src as (
    select
        dd.year_month,
        nvl(d.region, 'Unknown')     as region,
        nvl(p.category, 'Unknown')   as category,
        count(distinct f.order_id)   as order_count,
        sum(f.qty)                   as units,
        sum(f.gross_amount)          as gross_sales,
        sum(f.net_amount)            as net_sales
    from {{ ref('fct_sales') }} f
    join {{ ref('dim_date') }} dd
        on dd.date_key = f.order_date_key
    join {{ ref('dim_distributor') }} d
        on d.distributor_id = f.distributor_id
       and d.is_deleted = 'N'
    join {{ ref('dim_product') }} p
        on p.sku_id = f.sku_id
       and p.is_deleted = 'N'
    where f.is_deleted = 'N'
    group by dd.year_month, nvl(d.region, 'Unknown'), nvl(p.category, 'Unknown')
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
