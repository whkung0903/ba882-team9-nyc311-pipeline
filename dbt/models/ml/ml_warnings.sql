-- The dashboard's Warning section: one row per ML warning up to the as-of date.
--   complaint spikes: every day since history_start_date (or only the last
--     ml_spike_warning_days, if set above 0)
--   slow / late requests: requests created in the last ml_warning_days, the
--     ones the closing-time model did not train on
--   COMPLAINT_SPIKE : a borough x complaint type had far more requests than
--                     the ARIMA_PLUS model expected that day
--   SLOW_CLOSE      : a closed request took far longer than predicted
--   RUNNING_LATE    : an open request is already far past its predicted time
--                     ("far" = residual >= ml_slow_z typical model errors, log scale)
-- also_flagged_by_rule shows whether the simple rule (3x weekday median /
-- over type p90) caught it too.

{% set cutoff = as_of_date() %}

with spikes as (

    select
        a.complaint_date                          as warning_date,
        'COMPLAINT_SPIKE'                         as warning_type,
        a.borough,
        a.complaint_type,
        t.agency,
        cast(null as string)                      as request_id,
        a.top_address                             as incident_address,
        cast(null as float64)                     as latitude,
        cast(null as float64)                     as longitude,
        cast(a.complaint_count as float64)        as actual_value,
        a.expected_count                          as expected_value,
        'requests per day'                        as unit,
        round(safe_divide(a.complaint_count, greatest(a.expected_count, 1)), 2) as ratio,
        a.rule_alert_flag                         as also_flagged_by_rule,
        case
            when a.complaint_count >= 2 * a.upper_bound then 'HIGH'
            else 'MEDIUM'
        end                                       as severity,
        format(
            '%d %s requests in %s vs about %d expected',
            a.complaint_count, a.complaint_type, a.borough, cast(round(a.expected_count) as int64)
        )                                         as message
    from {{ ref('ml_freq_anomalies') }} a
    left join {{ ref('dim_complaint_type') }} t
        on a.complaint_type = t.complaint_type
    where a.is_ml_alert
      and a.complaint_date <= {{ cutoff }}
      {% if var('ml_spike_warning_days') | int > 0 %}
      and a.complaint_date > date_sub({{ cutoff }}, interval {{ var('ml_spike_warning_days') }} day)
      {% endif %}

),

slow_requests as (

    select
        created_date                              as warning_date,
        if(is_open_as_of, 'RUNNING_LATE', 'SLOW_CLOSE') as warning_type,
        borough,
        complaint_type,
        agency,
        cast(request_id as string)                as request_id,
        incident_address,
        latitude,
        longitude,
        observed_hours                            as actual_value,
        predicted_hours                           as expected_value,
        'hours to close'                          as unit,
        slowness_ratio                            as ratio,
        rule_over_p90_flag                        as also_flagged_by_rule,
        severity,
        format(
            '%s request %s after %.0f h (expected about %.0f h)',
            complaint_type,
            if(is_open_as_of, 'still open', 'closed'),
            observed_hours, predicted_hours
        )                                         as message
    from {{ ref('ml_closing_scores') }}
    where is_ml_alert

)

select
    *,
    {{ cutoff }} as reporting_cutoff_date
from (
    select * from spikes
    union all
    select * from slow_requests
)
