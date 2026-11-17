-- One row per request still open on the as-of date, with its age compared to
-- the usual (p90) time to close for its complaint type.
-- Types that almost never close are left out (is_structurally_open), otherwise
-- they would fill the list.
-- Includes requests created before history_start_date if they are still open.

with as_of as (

    select {{ as_of_date() }} as as_of_date

),

open_requests as (

    select r.*, a.as_of_date
    from {{ ref('int_requests_enriched') }} r
    cross join as_of a
    -- open on the as-of day = not closed yet, or closed after that day ended
    where (not r.is_closed or r.closed_at >= datetime(date_add(a.as_of_date, interval 1 day)))
      and r.created_date <= a.as_of_date

),

benchmarks as (

    select * from {{ ref('int_type_benchmarks') }}

),

aged as (

    select
        o.request_id,
        o.created_at,
        o.created_date,
        o.as_of_date,
        o.complaint_type,
        o.complaint_category,
        o.agency,
        o.borough,
        o.precinct,
        o.incident_address,
        o.status,
        o.has_dq_issue,
        date_diff(o.as_of_date, o.created_date, day) as age_days,
        -- age at the end of the as-of day
        round(datetime_diff(datetime(date_add(o.as_of_date, interval 1 day)), o.created_at, second) / 3600, 1) as age_hours,
        b.p90_resolution_hours as type_p90_hours
    from open_requests o
    left join benchmarks b
        on o.complaint_type = b.complaint_type
    where not coalesce(b.is_structurally_open, false)

)

select
    *,
    case
        when age_days < 7  then '0-6 days'
        when age_days < 14 then '7-13 days'
        when age_days < 30 then '14-29 days'
        else '30+ days'
    end as age_bucket,
    coalesce(age_hours > type_p90_hours, false) as is_overdue,
    if(age_hours > type_p90_hours, round(age_hours - type_p90_hours, 1), 0) as hours_over_p90
from aged
