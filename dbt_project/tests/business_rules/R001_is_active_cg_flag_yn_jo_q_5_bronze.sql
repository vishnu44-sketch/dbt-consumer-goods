-- rule_id: R001
-- layer: bronze
-- table: brz_products
-- column: is_active
-- description: is_active_cg_flag_yn_jo_q_5
-- severity: warn
-- rule_type: custom
-- created_by: openmetadata
-- test_definition: cgFlagYN
-- disabled_by: openmetadata (its test definition cgFlagYN is switched off in the Test Library)
{{ config(enabled=false, severity='warn', tags=['business_rule']) }}
-- Returns the BAD rows. 0 rows = PASS.
select t.*
from {{ source('bronze', 'brz_products') }} t
where t.is_active not in ('Y', 'N')
