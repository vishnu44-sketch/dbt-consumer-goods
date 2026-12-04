{# CHECKED distributors (ephemeral, never stored): EVERY bronze row, nothing dropped.
   - raw_*      : the values exactly as they arrived in BRONZE (for slv_distributors_rejected)
   - clean cols : trimmed (blank -> NULL), email lower case (R008: blank -> NULL, has_email = 'N'),
                  is_active repaired to Y/N (R009) - both are repaired, not rejected
   - rule_id / reject_reason : every failing check joined with '; ', NULL when the row is good
       R000  distributor_id is missing
       R007  extra copy of a duplicate distributor_id (the first copy, ordered like before, is kept) #}

select
    c.*,
    {{ yes_no('c.email is not null') }}                                     as has_email,
    rtrim(
           case when c.distributor_id is null then 'R000; ' end
        || case when c.distributor_id is not null and c.dup_row_num > 1 then 'R007; ' end
    , '; ')                                                                 as rule_id,
    rtrim(
           case when c.distributor_id is null then 'Missing key - distributor_id is blank; ' end
        || case when c.distributor_id is not null and c.dup_row_num > 1
                then 'Duplicate distributor - this distributor_id appears more than once; ' end
    , '; ')                                                                 as reject_reason
from (
    select
        {{ clean_text('t.distributor_id') }}                                as distributor_id,
        {{ clean_text('t.distributor_name') }}                              as distributor_name,
        {{ clean_text('t.region') }}                                        as region,
        {{ clean_text('t.city') }}                                          as city,
        {{ clean_email(clean_text('t.email')) }}                            as email,
        {{ yes_no("upper(trim(t.is_active)) in ('Y', 'YES', 'ACTIVE')") }}  as is_active,
        t.loaded_at,
        t.distributor_id                                                    as raw_distributor_id,
        t.distributor_name                                                  as raw_distributor_name,
        t.region                                                            as raw_region,
        t.city                                                              as raw_city,
        t.email                                                             as raw_email,
        t.is_active                                                         as raw_is_active,
        row_number() over (
            partition by trim(t.distributor_id)
            order by t.loaded_at desc, t.distributor_name, t.region, t.city, t.email, t.is_active
        )                                                                   as dup_row_num
    from {{ source('bronze', 'brz_distributors') }} t
) c
