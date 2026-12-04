{# Oracle 19c has no BOOLEAN column type, so flags are stored as 'Y' / 'N'. #}
{% macro yes_no(condition) -%}
    case when {{ condition }} then 'Y' else 'N' end
{%- endmacro %}
