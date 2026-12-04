{# Percentage of numerator / denominator. Returns NULL instead of a
   divide-by-zero error when the denominator is 0. #}
{% macro pct(numerator, denominator, decimals=1) -%}
    round(({{ numerator }}) / nullif({{ denominator }}, 0) * 100, {{ decimals }})
{%- endmacro %}
