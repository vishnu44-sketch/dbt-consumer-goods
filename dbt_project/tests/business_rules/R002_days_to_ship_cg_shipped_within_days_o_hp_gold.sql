-- rule_id: R002
-- layer: gold
-- table: fct_sales
-- column: days_to_ship
-- description: days_to_ship_cg_shipped_within_days_o_hp_f
-- severity: error
-- rule_type: custom
-- created_by: openmetadata
-- test_definition: cgShippedWithinDays
-- disabled_by: openmetadata (its test definition cgShippedWithinDays is switched off in the Test Library)
{{ config(enabled=false, severity='error', tags=['business_rule']) }}
-- Returns the BAD rows. 0 rows = PASS.
select t.*
from {{ ref('fct_sales') }} t
where t.is_deleted = 'N'
  and t.days_to_ship > 5
