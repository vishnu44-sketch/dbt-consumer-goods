{# Keeps one row per key: the most recently loaded one. Use it as a CTE body:
     with customers as ( {{ deduplicate(source('stg', 'stg_customers'), 'customer_id') }} )
   The result has an extra column, dedup_row_num, which is always 1. #}
{% macro deduplicate(relation, key, order_by='loaded_at desc') -%}
    select *
    from (
        select
            t.*,
            row_number() over (partition by {{ key }} order by {{ order_by }}) as dedup_row_num
        from {{ relation }} t
    )
    where dedup_row_num = 1
{%- endmacro %}
