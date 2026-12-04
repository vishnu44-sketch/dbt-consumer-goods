{# One row per calendar day from var('date_start') to var('date_end').
   Day and month names are formatted with NLS_DATE_LANGUAGE=ENGLISH and the
   day of week is computed from the ISO week start (Monday), so the result
   does not depend on the session's NLS language or territory.

   INCREMENTAL (merge on date_key): a day never changes, so each run only
   INSERTS the days that are not in the table yet (e.g. after date_end is moved
   forward). Existing days are never updated or removed (is_deleted stays 'N').
   First run / --full-refresh loads every day. #}

{{ config(
    materialized='incremental',
    incremental_strategy='merge',
    unique_key='date_key',
    merge_exclude_columns=['inserted_at']
) }}

{% set now_ts = 'cast(systimestamp as timestamp)' %}

with days as (
    select date '{{ var("date_start") }}' + level - 1 as calendar_date
    from dual
    connect by level <= date '{{ var("date_end") }}' - date '{{ var("date_start") }}' + 1
),

src as (
    select
        to_number(to_char(calendar_date, 'YYYYMMDD'))                         as date_key,
        calendar_date,
        to_number(to_char(calendar_date, 'DD'))                               as day_of_month,
        to_char(calendar_date, 'fmDay', 'NLS_DATE_LANGUAGE=ENGLISH')          as day_name,
        trunc(calendar_date) - trunc(calendar_date, 'IW') + 1                 as day_of_week,
        to_number(to_char(calendar_date, 'IW'))                               as week_of_year,
        to_number(to_char(calendar_date, 'MM'))                               as month_num,
        to_char(calendar_date, 'fmMonth', 'NLS_DATE_LANGUAGE=ENGLISH')        as month_name,
        to_char(calendar_date, 'YYYY-MM')                                     as year_month,
        'Q' || to_char(calendar_date, 'Q')                                    as quarter,
        to_number(to_char(calendar_date, 'YYYY'))                             as year_num,
        {{ yes_no("trunc(calendar_date) - trunc(calendar_date, 'IW') + 1 in (6, 7)") }} as is_weekend
    from days
)

select
    src.*,
    'N'            as is_deleted,
    {{ now_ts }}   as inserted_at,
    {{ now_ts }}   as updated_at
from src
{% if is_incremental() %}
-- only the days that are not in the table yet
where not exists (select 1 from {{ this }} t where t.date_key = src.date_key)
{% endif %}
