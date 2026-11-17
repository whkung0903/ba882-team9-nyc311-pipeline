-- One row per request (same grain as staging), with the seed lookups and the
-- flags that the marts need.

with requests as (

    select * from {{ ref('stg_nyc311__service_requests') }}

),

categories as (

    select * from {{ ref('seed_complaint_categories') }}

),

outcomes as (

    select * from {{ ref('seed_resolution_outcomes') }}

),

day_types as (

    select * from {{ ref('seed_day_types') }}

),

joined as (

    select
        r.*,
        c.category as complaint_category,
        o.resolution_outcome,
        o.is_duplicate,
        d.day_type,
        d.is_holiday
    from requests r
    left join categories c
        on r.complaint_type = c.complaint_type
    -- seed key = the text with only lowercase letters and digits kept,
    -- so the join doesn't care about punctuation or encoding
    left join outcomes o
        on regexp_replace(lower(r.resolution_description), r'[^a-z0-9]', '') = o.resolution_key
    left join day_types d
        on date(r.created_at) = d.date

),

final as (

    select
        request_id,

        -- when
        created_at,
        closed_at,
        resolution_updated_at,
        date(created_at)                                    as created_date,
        extract(hour from created_at)                       as created_hour,
        day_type,
        coalesce(is_holiday, false)                         as is_holiday,

        -- what
        agency,
        agency_name,
        complaint_type,
        coalesce(complaint_category, 'Uncategorized')       as complaint_category,
        descriptor,
        channel,

        -- where
        borough,
        incident_zip,
        incident_address,
        street_name,
        city,
        location_type,
        address_type,
        community_board,
        council_district,
        -- 'Precinct 75' -> 75, 'Unspecified' -> null
        safe_cast(regexp_extract(police_precinct, r'\d+') as int64) as precinct,
        bbl,
        latitude,
        longitude,

        -- status / resolution
        status,
        coalesce(status = 'Closed', false)                  as is_closed,
        case
            when status = 'Closed' and closed_at >= created_at
                then round(datetime_diff(closed_at, created_at, second) / 3600, 2)
        end                                                 as resolution_hours,
        resolution_description,
        coalesce(resolution_outcome, 'other')               as resolution_outcome,
        coalesce(resolution_outcome = 'no_violation_found', false) as is_no_violation,
        coalesce(is_duplicate, false)                       as is_duplicate,

        -- data quality flags
        coalesce(closed_at < created_at, false)             as dq_closed_before_created,
        coalesce(closed_at = created_at, false)             as dq_zero_duration,
        -- status says closed but no close date, or the other way around
        coalesce((status = 'Closed') != (closed_at is not null), false) as dq_status_mismatch,

        last_seen_run_date,
        _loaded_at

    from joined

)

select
    *,
    (dq_closed_before_created or dq_zero_duration or dq_status_mismatch) as has_dq_issue
from final
