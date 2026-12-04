{# True when ANY of the given columns differs between two rows.
   NULL-safe: in Oracle, decode(a, b, 0, 1) treats NULL = NULL as "same",
   while the normal a <> b would ignore NULLs.
   Used by incremental models to find rows that really changed:
     where {{ is_changed(['qty', 'unit_price'], 'src', 'tgt') }}
   ->   where (decode(src.qty, tgt.qty, 0, 1) = 1 or decode(src.unit_price, tgt.unit_price, 0, 1) = 1) #}
{% macro is_changed(columns, new_alias, old_alias) -%}
    (
    {%- for col in columns %}
        decode({{ new_alias }}.{{ col }}, {{ old_alias }}.{{ col }}, 0, 1) = 1
        {%- if not loop.last %} or{% endif %}
    {%- endfor %}
    )
{%- endmacro %}
