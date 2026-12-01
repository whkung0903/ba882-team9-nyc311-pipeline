-- Rows for the fair closing-time test (see ml_closing_fair_test).
--   test  = cleanly closed requests created in a 30-day window that starts
--           ml_fair_test_offset_days before the as-of date (old enough to have closed)
--   train = cleanly closed requests created at least benchmark_min_age_days
--           before that window (same 30-day buffer as the live model), 25% sample
-- Built only with --vars '{ml_compare_models: true}'.

{{ config(enabled=var('ml_compare_models', false)) }}

{% set cutoff = as_of_date() %}
{% set test_start = "date_sub(" ~ cutoff ~ ", interval " ~ var('ml_fair_test_offset_days') ~ " day)" %}
{% set sample_rate = var('ml_closing_sample_rate') %}

with requests as (

    select
        r.*,
        case
            when r.created_date >= {{ test_start }}
             and r.created_date <  date_add({{ test_start }}, interval 30 day) then 'test'
            when r.created_date <= date_sub({{ test_start }}, interval {{ var('benchmark_min_age_days') }} day) then 'train'
        end as split
    from {{ ref('int_requests_enriched') }} r
    left join {{ ref('int_type_benchmarks') }} b
        on r.complaint_type = b.complaint_type
    where r.created_date >= '{{ var("history_start_date") }}'
      and r.is_closed
      and not r.is_duplicate
      and not r.has_dq_issue
      and r.resolution_hours > 0
      and not coalesce(b.is_structurally_open, false)

)

select
    request_id,
    split,
    created_date,
    {{ closing_features() }},
    ln(1 + resolution_hours) as log_resolution_hours
from requests
where split = 'test'
   or (split = 'train'
       {% if sample_rate < 1 %}
       and mod(abs(farm_fingerprint(cast(request_id as string))), 1000) < {{ (sample_rate * 1000) | int }}
       {% endif %})
