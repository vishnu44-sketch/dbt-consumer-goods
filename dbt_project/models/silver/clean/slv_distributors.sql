{{ config(
    materialized = 'incremental',
    incremental_strategy = 'merge',
    unique_key = 'distributor_id',
    merge_exclude_columns = ['inserted_at']
) }}

{# SILVER distributors: one clean row per distributor = the GOOD rows of int_distributors_checked.
   - text trimmed (blank -> NULL), email lower case (R008: blank email -> NULL, has_email = 'N')
   - is_active standardised to 'Y' / 'N' (R009: Y, YES, ACTIVE in any case -> 'Y')
   - extra copies of duplicates (R007) and rows without distributor_id (R000) go to
     slv_distributors_rejected instead - no bronze row is dropped silently

   INCREMENTAL (merge on the key): each run compares the latest clean rows (src)
   with this table and outputs ONLY the rows that need an action:
     a) key not in this table yet                      -> inserted
     b) key exists and a column changed, or the row
        was marked deleted before and is back          -> updated (is_deleted = 'N')
     c) key in this table but not in src any more
        (removed from the source, or now rejected)     -> soft delete (is_deleted = 'Y')
   Unchanged rows are not output, so the merge skips them (updated_at stays as it was).
   loaded_at is NOT compared: bronze is reloaded every run, so it always changes.
   inserted_at is never overwritten by an update (merge_exclude_columns).
   --full-refresh rebuilds the table from src (all rows inserted now). #}

{%- set columns         = ['distributor_id', 'distributor_name', 'region', 'city', 'email', 'has_email', 'is_active', 'loaded_at'] %}
{%- set key_columns     = ['distributor_id'] %}
{%- set compare_columns = ['distributor_name', 'region', 'city', 'email', 'has_email', 'is_active'] %}
{%- set now             = 'cast(systimestamp as timestamp)' %}

with src as (
    select
        distributor_id,
        distributor_name,
        region,
        city,
        email,
        has_email,
        is_active,
        loaded_at
    from {{ ref('int_distributors_checked') }}
    where rule_id is null
)

{% if not is_incremental() %}

select
    s.*,
    {{ now }}  as inserted_at,
    {{ now }}  as updated_at,
    'N'        as is_deleted
from src s

{% else %}

-- a) new rows and b) changed / returning rows
select
    s.*,
    coalesce(t.inserted_at, {{ now }})  as inserted_at,
    {{ now }}                            as updated_at,
    'N'                                 as is_deleted
from src s
left join {{ this }} t
    on {% for k in key_columns %}{% if not loop.first %} and {% endif %}t.{{ k }} = s.{{ k }}{% endfor %}
where t.{{ key_columns[0] }} is null
   or t.is_deleted = 'Y'
   or {{ is_changed(compare_columns, 's', 't') }}

union all

-- c) rows no longer in the latest clean data -> soft delete, other columns unchanged
select
    {% for c in columns %}t.{{ c }},
    {% endfor %}t.inserted_at,
    {{ now }}  as updated_at,
    'Y'        as is_deleted
from {{ this }} t
where t.is_deleted = 'N'
  and not exists (
        select 1 from src s
        where {% for k in key_columns %}{% if not loop.first %} and {% endif %}s.{{ k }} = t.{{ k }}{% endfor %}
  )

{% endif %}
