{# Dashboard: the var('top_n_products') SKUs with the highest net sales
   (shipped + pending), with their share of total net sales of all SKUs.
   Ties are broken by sku_id so every rank is unique.
   Uses CURRENT rows only (is_deleted = 'N'); soft-deleted fact/dim rows are ignored.

   INCREMENTAL (merge on sku_id). Each run writes only:
     - SKUs that enter the top list                     -> inserted
     - SKUs whose rank or numbers changed (or are back) -> updated (is_deleted = 'N')
     - SKUs that dropped out of the top list            -> is_deleted = 'Y'
   Unchanged rows are skipped. The current top list = the rows with is_deleted = 'N'
   (Power BI and other readers must use that filter). inserted_at is never
   overwritten (merge_exclude_columns). First run / --full-refresh loads every row. #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='sku_id',
    merge_exclude_columns=['inserted_at']
) }}

{% set key_cols = ['sku_id'] %}
{% set columns = ['sales_rank', 'sku_id', 'product_name', 'category', 'units', 'net_sales', 'share_of_sales_pct'] %}
{% set compare_cols = ['sales_rank', 'product_name', 'category', 'units', 'net_sales', 'share_of_sales_pct'] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with product_sales as (
    select
        sku_id,
        sum(qty)          as units,
        sum(net_amount)   as net_sales
    from {{ ref('fct_sales') }}
    where is_deleted = 'N'
    group by sku_id
),

ranked as (
    select
        ps.sku_id,
        ps.units,
        ps.net_sales,
        row_number() over (order by ps.net_sales desc, ps.sku_id)   as sales_rank,
        sum(ps.net_sales) over ()                                   as total_net_sales
    from product_sales ps
),

src as (
    select
        r.sales_rank,
        r.sku_id,
        p.product_name,
        p.category,
        r.units,
        r.net_sales,
        {{ pct('r.net_sales', 'r.total_net_sales', 2) }}   as share_of_sales_pct
    from ranked r
    join {{ ref('dim_product') }} p
        on p.sku_id = r.sku_id
       and p.is_deleted = 'N'
    where r.sales_rank <= {{ var("top_n_products") }}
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
