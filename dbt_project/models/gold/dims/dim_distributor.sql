{# GOLD distributor dimension. One row per distributor. Cleaning and
   de-duplication happen in silver.

   INCREMENTAL (merge on distributor_id). Each run writes only:
     - new distributors                                  -> inserted
     - distributors whose columns or is_deleted changed  -> updated
     - current distributors no longer in silver          -> is_deleted = 'Y'
   Unchanged distributors are skipped. inserted_at is never overwritten
   (merge_exclude_columns). First run / --full-refresh loads every row. #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='distributor_id',
    merge_exclude_columns=['inserted_at']
) }}

{% set key_cols = ['distributor_id'] %}
{% set business_cols = ['distributor_name', 'region', 'city', 'email', 'has_email', 'is_active'] %}
{% set now_ts = 'cast(systimestamp as timestamp)' %}

with src as (
    select
        distributor_id,
        distributor_name,
        region,
        city,
        email,
        has_email,
        is_active,
        is_deleted
    from {{ ref('slv_distributors') }}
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
    on tgt.distributor_id = src.distributor_id
where tgt.distributor_id is null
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
  and not exists (select 1 from src where src.distributor_id = tgt.distributor_id)

{% else %}

select
    src.*,
    {{ now_ts }}   as inserted_at,
    {{ now_ts }}   as updated_at
from src

{% endif %}
