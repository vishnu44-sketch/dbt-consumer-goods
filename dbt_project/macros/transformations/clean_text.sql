{# Trim spaces; text that is empty after trimming becomes NULL. #}
{% macro clean_text(column) -%}
    nullif(trim({{ column }}), '')
{%- endmacro %}
