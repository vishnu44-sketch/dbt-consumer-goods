{{ config(
    materialized = 'incremental',
    incremental_strategy = 'merge',
    unique_key = 'batch_id',
    merge_exclude_columns = ['inserted_at']
) }}

{# SILVER production batches: one valid row per batch = the GOOD rows of int_production_batches_checked.
   Rows that cannot be fixed go to slv_production_batches_rejected (no bronze row is dropped silently):
   - R002: expiry_date on or before mfg_date
   - R005: qty_rejected greater than qty_produced
   - R006: SKU not in slv_products
   - R007: extra copies of a duplicate batch_id;  R000: rows without batch_id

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

{%- set columns         = ['batch_id', 'plant_id', 'sku_id', 'mfg_date', 'expiry_date', 'qty_produced', 'qty_rejected', 'loaded_at'] %}
{%- set key_columns     = ['batch_id'] %}
{%- set compare_columns = ['plant_id', 'sku_id', 'mfg_date', 'expiry_date', 'qty_produced', 'qty_rejected'] %}
{%- set now             = 'cast(systimestamp as timestamp)' %}

with src as (
    select
        batch_id,
        plant_id,
        sku_id,
        mfg_date,
        expiry_date,
        qty_produced,
        qty_rejected,
        loaded_at
    from {{ ref('int_production_batches_checked') }}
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
