{# Business rule for revenue: quantity x price, less the line discount (%). #}
{% macro net_amount(quantity, unit_price, discount_pct) -%}
    round({{ quantity }} * {{ unit_price }} * (1 - {{ discount_pct }} / 100), 2)
{%- endmacro %}
