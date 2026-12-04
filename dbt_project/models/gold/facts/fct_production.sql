{# GOLD production fact. One row per production batch, with good quantity,
   rejection % and yield %. Only batches whose product exists in dim_product.

   A batch is CURRENT (is_deleted = 'N') only when its silver row and its
   product are current; otherwise it is kept with is_deleted = 'Y'.

   INCREMENTAL (merge on batch_id). Each run writes only new batches,
   changed batches (any column or is_deleted) and current batches that are no
   longer in silver (-> is_deleted = 'Y'). Unchanged batches are skipped.
   inserted_at is never overwritten (merge_exclude_columns). #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='batch_id',
    merge_exclude_columns=['inserted_at']
) }}

{% set key_cols = ['batch_id'] %}
{% set business_cols = ['plant_id', 'sku_id', 'mfg_date', 'mfg_date_key', 'expiry_date', 'qty_produced',
                        'qty_rejected', 'qty_good', 'rejection_pct', 'yield_pct'] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with src as (
    select
        b.batch_id,
        b.plant_id,
        b.sku_id,
        b.mfg_date,
        to_number(to_char(b.mfg_date, 'YYYYMMDD'))           as mfg_date_key,
        b.expiry_date,
        b.qty_produced,
        b.qty_rejected,
        b.qty_produced - b.qty_rejected                      as qty_good,
        {{ pct('b.qty_rejected', 'b.qty_produced') }}                  as rejection_pct,
        {{ pct('b.qty_produced - b.qty_rejected', 'b.qty_produced') }} as yield_pct,
        {{ yes_no("b.is_deleted = 'Y' or p.is_deleted = 'Y'") }}       as is_deleted
    from {{ ref('slv_production_batches') }} b
    join {{ ref('dim_product') }} p
        on p.sku_id = b.sku_id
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
    on tgt.batch_id = src.batch_id
where tgt.batch_id is null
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
  and not exists (select 1 from src where src.batch_id = tgt.batch_id)

{% else %}

select
    src.*,
    {{ now_ts }}   as inserted_at,
    {{ now_ts }}   as updated_at
from src

{% endif %}
