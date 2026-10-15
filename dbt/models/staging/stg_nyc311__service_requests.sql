-- One row per service request, carrying its most recently extracted state.
--
-- Both raw streams are appended daily and overlap (a request opened and
-- closed on the same day appears in both). Every extraction returns the
-- request's current state at that moment, so the latest _loaded_at wins.

with unioned as (

    select * from {{ source('nyc311_raw', 'service_requests_created') }}
    union all
    select * from {{ source('nyc311_raw', 'service_requests_updated') }}

),

latest as (

    select *
    from unioned
    qualify row_number() over (
        partition by unique_key
        order by _loaded_at desc, _run_date desc
    ) = 1

),

renamed as (

    select
        -- ids
        unique_key                                         as request_id,

        -- timestamps (NYC local time, as published)
        safe_cast(created_date as datetime)                as created_at,
        safe_cast(closed_date as datetime)                 as closed_at,
        safe_cast(due_date as datetime)                    as due_at,
        safe_cast(resolution_action_updated_date as datetime) as resolution_updated_at,

        -- what
        agency,
        agency_name,
        complaint_type,
        descriptor,
        status,
        resolution_description,
        open_data_channel_type                             as channel,

        -- where
        upper(borough)                                     as borough,
        incident_zip,
        incident_address,
        street_name,
        city,
        location_type,
        address_type,
        community_board,
        council_district,
        police_precinct,
        bbl,
        safe_cast(latitude as float64)                     as latitude,
        safe_cast(longitude as float64)                    as longitude,

        -- load metadata
        _stream                                            as last_seen_stream,
        _run_date                                          as last_seen_run_date,
        _loaded_at

    from latest

)

select * from renamed
