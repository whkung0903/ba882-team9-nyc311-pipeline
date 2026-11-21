-- One row per complaint type: the seed list plus any type that shows up in
-- the data, with its category, main agency and volume since history_start_date.
-- Types that are in the data but missing from the seed are kept as
-- 'Uncategorized' so they don't disappear.

with seed as (

    select * from {{ ref('seed_complaint_categories') }}

),

volume as (

    select
        complaint_type,
        count(*) as n_requests,
        -- most common agency, for types that aren't in the seed
        approx_top_count(agency, 1)[offset(0)].value as top_agency
    from {{ ref('int_requests_enriched') }}
    where created_date >= '{{ var("history_start_date") }}'
    group by complaint_type

),

all_types as (

    select complaint_type from seed
    union distinct
    select complaint_type from volume

)

select
    t.complaint_type,
    coalesce(s.category, 'Uncategorized') as complaint_category,
    coalesce(s.agency, v.top_agency)      as agency,
    coalesce(v.n_requests, 0)             as n_requests,
    s.complaint_type is not null          as is_in_seed
from all_types t
left join seed s   on t.complaint_type = s.complaint_type
left join volume v on t.complaint_type = v.complaint_type
