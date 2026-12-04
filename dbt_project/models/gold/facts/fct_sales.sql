{# GOLD sales fact. One row per sales order line (shipped and pending).
   Category and region are not stored here: join dim_product / dim_distributor.
   The inner joins to the dims keep only lines whose product and distributor
   exist, so the relationships tests always hold.

   A line is CURRENT (is_deleted = 'N') only when its silver row and both its
   dim rows are current; otherwise it is kept with is_deleted = 'Y'.

   INCREMENTAL (merge on order_id + line_no). Each run writes only new lines,
   changed lines (any column or is_deleted) and current lines that are no
   longer in silver (-> is_deleted = 'Y'). Unchanged lines are skipped.
   inserted_at is never overwritten (merge_exclude_columns). #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key=['order_id', 'line_no'],
    merge_exclude_columns=['inserted_at']
) }}

{% set key_cols = ['order_id', 'line_no'] %}
{% set business_cols = ['distributor_id', 'sku_id', 'order_date', 'order_date_key', 'ship_date', 'days_to_ship',
                        'is_shipped', 'qty', 'unit_price', 'discount_pct', 'gross_amount', 'net_amount'] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with src as (
    select
        s.order_id,
        s.line_no,
        s.distributor_id,
        s.sku_id,
        s.order_date,
        to_number(to_char(s.order_date, 'YYYYMMDD'))                          as order_date_key,
        s.ship_date,
        trunc(s.ship_date) - trunc(s.order_date)                              as days_to_ship,
        {{ yes_no('s.ship_date is not null') }}                               as is_shipped,
        s.qty,
        s.unit_price,
        s.discount_pct,
        s.qty * s.unit_price                                                  as gross_amount,
        {{ net_amount('s.qty', 's.unit_price', 'coalesce(s.discount_pct, 0)') }} as net_amount,
        {{ yes_no("s.is_deleted = 'Y' or p.is_deleted = 'Y' or d.is_deleted = 'Y'") }} as is_deleted
    from {{ ref('slv_sales_orders') }} s
    join {{ ref('dim_product') }} p
        on p.sku_id = s.sku_id
    join {{ ref('dim_distributor') }} d
        on d.distributor_id = s.distributor_id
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
    on tgt.order_id = src.order_id
   and tgt.line_no = src.line_no
where tgt.order_id is null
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
  and not exists (
      select 1 from src
      where src.order_id = tgt.order_id
        and src.line_no = tgt.line_no
  )

{% else %}

select
    src.*,
    {{ now_ts }}   as inserted_at,
    {{ now_ts }}   as updated_at
from src

{% endif %}
