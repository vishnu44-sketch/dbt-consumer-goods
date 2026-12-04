{# Standard email format: no surrounding spaces, lower case. #}
{% macro clean_email(column) -%}
    lower(trim({{ column }}))
{%- endmacro %}
