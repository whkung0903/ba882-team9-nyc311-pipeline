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
        countif(is_closed and not is_duplicate and not has_dq_issue) as n_benchmark
    from requests
    group by complaint_type

),

-- exact percentiles (approx_quantiles can change a little between runs)
percentiles as (

    select distinct
        complaint_type,
        percentile_cont(resolution_hours, 0.5) over (partition by complaint_type) as p50,
        percentile_cont(resolution_hours, 0.9) over (partition by complaint_type) as p90
    from requests
    where is_closed and not is_duplicate and not has_dq_issue

)

select
    t.complaint_type,
    t.n_requests,
    t.n_closed,
    t.n_benchmark,
    round(safe_divide(t.n_open, t.n_requests), 3) as open_rate,

    -- too few clean closes -> leave the benchmark empty
    if(t.n_benchmark >= {{ var('benchmark_min_closed') }}, round(p.p50, 2), null) as p50_resolution_hours,
    if(t.n_benchmark >= {{ var('benchmark_min_closed') }}, round(p.p90, 2), null) as p90_resolution_hours,

    -- types that mostly never close (e.g. tree work orders, taxi complaints)
    (safe_divide(t.n_open, t.n_requests) > {{ var('structural_open_rate') }} or t.n_closed = 0) as is_structurally_open

from by_type t
left join percentiles p on t.complaint_type = p.complaint_type
