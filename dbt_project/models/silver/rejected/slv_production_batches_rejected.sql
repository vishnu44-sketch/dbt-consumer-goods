{# REJECTED production batches: bronze rows that failed a check, with the values exactly
   as they arrived (not repaired) so the business can see and fix them at source.

   INCREMENTAL (merge on reject_key). reject_key = '<batch_id> | <rule_id(s)> | <copy no>':
   the cleaned batch_id ('(blank)' when missing), the failed rule(s), and a copy number
   that tells apart several rejected rows with the same batch_id and rules. Each run writes only:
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

{% set business_cols = ['batch_id', 'plant_id', 'sku_id', 'mfg_date', 'expiry_date', 'qty_produced', 'qty_rejected',
                        'rule_id', 'reject_reason'] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with checked as (
    select
        raw_batch_id                        as batch_id,
        raw_plant_id                        as plant_id,
        raw_sku_id                          as sku_id,
        raw_mfg_date                        as mfg_date,
        raw_expiry_date                     as expiry_date,
        raw_qty_produced                    as qty_produced,
        raw_qty_rejected                    as qty_rejected,
        rule_id,
        reject_reason,
        loaded_at,
        nvl(batch_id, '(blank)')            as source_key
    from {{ ref('int_production_batches_checked') }}
    where rule_id is not null
),

src as (
    select
        c.batch_id,
        c.plant_id,
        c.sku_id,
        c.mfg_date,
        c.expiry_date,
        c.qty_produced,
        c.qty_rejected,
        c.rule_id,
        c.reject_reason,
        c.loaded_at,
        c.source_key || ' | ' || c.rule_id || ' | ' || row_number() over (
            partition by c.source_key, c.rule_id
            order by c.batch_id, c.plant_id, c.sku_id, c.mfg_date, c.expiry_date, c.qty_produced, c.qty_rejected
        )                                   as reject_key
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
