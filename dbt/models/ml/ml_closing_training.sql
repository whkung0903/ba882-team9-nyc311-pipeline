-- Training data for the closing-time model: one row per cleanly closed request
-- (closed, not a duplicate, no data quality flag, positive duration).
-- Same window as int_type_benchmarks: only requests created at least
-- benchmark_min_age_days before the as-of date, so slow requests have had time
-- to close and the model isn't trained only on the quick ones.
-- Structurally open types (mostly never close) are left out.

{% set cutoff = as_of_date() %}
{% set sample_rate = var('ml_closing_sample_rate') %}

with requests as (

    select r.*
    from {{ ref('int_requests_enriched') }} r
    left join {{ ref('int_type_benchmarks') }} b
        on r.complaint_type = b.complaint_type
    where r.created_date >= '{{ var("history_start_date") }}'
      and r.created_date <= date_sub({{ cutoff }}, interval {{ var('benchmark_min_age_days') }} day)
      and r.is_closed
      and not r.is_duplicate
      and not r.has_dq_issue
      and r.resolution_hours > 0
      and not coalesce(b.is_structurally_open, false)
      {% if sample_rate < 1 %}
      -- deterministic sample, so reruns train on the same rows
      and mod(abs(farm_fingerprint(cast(r.request_id as string))), 1000) < {{ (sample_rate * 1000) | int }}
      {% endif %}

)

select
    request_id,
    {{ closing_features() }},
    ln(1 + resolution_hours) as log_resolution_hours
from requests
