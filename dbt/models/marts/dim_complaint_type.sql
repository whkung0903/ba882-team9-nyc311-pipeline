-- One row per complaint type, for dashboard filters.
-- Focus types = the top focus_type_count types by number of requests since
-- history_start_date.

with types as (

    select * from {{ ref('int_complaint_types') }}

),

benchmarks as (

    select * from {{ ref('int_type_benchmarks') }}

),

joined as (

    select
        t.complaint_type,
        t.complaint_category,
        t.agency,
        t.n_requests,
        b.p50_resolution_hours,
        b.p90_resolution_hours,
        b.open_rate,
        coalesce(b.is_structurally_open, false) as is_structurally_open
    from types t
    left join benchmarks b on t.complaint_type = b.complaint_type

)

select
    *,
    row_number() over (order by n_requests desc, complaint_type) as volume_rank,
    row_number() over (order by n_requests desc, complaint_type) <= {{ var('focus_type_count') }} as is_focus_type
from joined
