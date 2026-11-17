-- How long each complaint type usually takes to close.
--
-- Only uses requests created at least benchmark_min_age_days before the as-of
-- date. Recent requests haven't had time to close yet, so including them would
-- make p90 too low and the open rate too high.
-- p50/p90 use clean closes only (closed, not a duplicate, no data quality flag).

with requests as (

    select *
    from {{ ref('int_requests_enriched') }}
    where created_date >= '{{ var("history_start_date") }}'
      and created_date <= date_sub({{ as_of_date() }}, interval {{ var('benchmark_min_age_days') }} day)

),

by_type as (

    select
        complaint_type,
        count(*)                                                    as n_requests,
        countif(is_closed)                                          as n_closed,
        countif(not is_closed)                                      as n_open,
        countif(is_closed and not is_duplicate and not has_dq_issue) as n_benchmark,
        approx_quantiles(
            if(is_closed and not is_duplicate and not has_dq_issue, resolution_hours, null),
            100
        )                                                           as hour_quantiles
    from requests
    group by complaint_type

)

select
    complaint_type,
    n_requests,
    n_closed,
    n_benchmark,
    round(safe_divide(n_open, n_requests), 3) as open_rate,

    -- too few clean closes -> leave the benchmark empty
    if(n_benchmark >= {{ var('benchmark_min_closed') }}, hour_quantiles[safe_offset(50)], null) as p50_resolution_hours,
    if(n_benchmark >= {{ var('benchmark_min_closed') }}, hour_quantiles[safe_offset(90)], null) as p90_resolution_hours,

    -- types that mostly never close (e.g. tree work orders, taxi complaints)
    (safe_divide(n_open, n_requests) > {{ var('structural_open_rate') }} or n_closed = 0) as is_structurally_open

from by_type
