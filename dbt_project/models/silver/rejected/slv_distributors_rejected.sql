{# REJECTED distributors: bronze rows that failed a check, with the values exactly as
   they arrived (not repaired) so the business can see and fix them at source.

   INCREMENTAL (merge on reject_key). reject_key = '<distributor_id> | <rule_id(s)> | <copy no>':
   the cleaned distributor_id ('(blank)' when missing), the failed rule(s), and a copy
   number that tells apart several rejected rows with the same id and rules. Each run writes only:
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

{% set business_cols = ['distributor_id', 'distributor_name', 'region', 'city', 'email', 'is_active',
                        'rule_id', 'reject_reason'] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with checked as (
    select
        raw_distributor_id                  as distributor_id,
        raw_distributor_name                as distributor_name,
        raw_region                          as region,
        raw_city                            as city,
        raw_email                           as email,
        raw_is_active                       as is_active,
        rule_id,
        reject_reason,
        loaded_at,
        nvl(distributor_id, '(blank)')      as source_key
    from {{ ref('int_distributors_checked') }}
    where rule_id is not null
),

src as (
    select
        c.distributor_id,
        c.distributor_name,
        c.region,
        c.city,
        c.email,
        c.is_active,
        c.rule_id,
        c.reject_reason,
        c.loaded_at,
        c.source_key || ' | ' || c.rule_id || ' | ' || row_number() over (
            partition by c.source_key, c.rule_id
            order by c.distributor_id, c.distributor_name, c.region, c.city, c.email, c.is_active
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
