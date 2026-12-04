{{ config(
    materialized = 'incremental',
    incremental_strategy = 'merge',
    unique_key = ['order_id', 'line_no'],
    merge_exclude_columns = ['inserted_at']
) }}

{# SILVER sales orders: one valid row per order line.
   Rows breaking a rule (R000, R001, R003, R004, R006, R007, R011 - see
   intermediate/int_sales_orders_checked.sql) go to slv_sales_orders_rejected
   instead, so bronze rows = current slv_sales_orders rows + slv_sales_orders_rejected.
   Lines with no ship date are pending and kept.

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

{%- set columns         = ['order_id', 'line_no', 'distributor_id', 'sku_id', 'order_date', 'ship_date', 'qty', 'unit_price', 'discount_pct', 'loaded_at'] %}
{%- set key_columns     = ['order_id', 'line_no'] %}
{%- set compare_columns = ['distributor_id', 'sku_id', 'order_date', 'ship_date', 'qty', 'unit_price', 'discount_pct'] %}
{%- set now             = 'cast(systimestamp as timestamp)' %}

with src as (
    select
        order_id,
        line_no,
        distributor_id,
        sku_id,
        order_date,
        ship_date,
        qty,
        unit_price,
        discount_pct,
        loaded_at
    from {{ ref('int_sales_orders_checked') }}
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
