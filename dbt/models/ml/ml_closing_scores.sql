-- One row per request created in the last ml_warning_days, with the model's
-- predicted closing time next to what actually happened:
--   closed requests -> actual resolution hours
--   still open on the as-of day -> age so far (the request is at least this slow)
-- The pre-hook retrains the model (closing_time_model) on ml_closing_training.

{{ config(pre_hook="{{ train_closing_model() }}") }}

-- depends_on: {{ ref('ml_closing_training') }}

{% set cutoff = as_of_date() %}

with scope as (

    select
        r.*,
        {{ cutoff }} as as_of_date,
        -- open on the as-of day = not closed yet, or closed after that day ended
        (not r.is_closed or r.closed_at >= datetime(date_add({{ cutoff }}, interval 1 day))) as is_open_as_of,
        b.p90_resolution_hours as type_p90_hours,
        b.p50_resolution_hours as type_p50_hours
    from {{ ref('int_requests_enriched') }} r
    left join {{ ref('int_type_benchmarks') }} b
        on r.complaint_type = b.complaint_type
    where r.created_date > date_sub({{ cutoff }}, interval {{ var('ml_warning_days') }} day)
      and r.created_date <= {{ cutoff }}
      and not r.is_duplicate
      and not r.has_dq_issue
      and not coalesce(b.is_structurally_open, false)

),

to_score as (

    select
        request_id,
        created_date,
        as_of_date,
        incident_address,
        latitude,
        longitude,
        is_open_as_of,
        type_p90_hours,
        type_p50_hours,
        if(
            is_open_as_of,
            round(datetime_diff(datetime(date_add(as_of_date, interval 1 day)), created_at, second) / 3600, 1),
            resolution_hours
        ) as observed_hours,
        {{ closing_features() }}
    from scope

),

predicted as (

    select *
    from ml.predict(
        model {{ ml_model_name('closing_time_model') }},
        (select * from to_score)
    )

),

compared as (

    select
        * except (predicted_log_resolution_hours),
        predicted_log_resolution_hours                                  as predicted_log_hours,
        round(greatest(exp(predicted_log_resolution_hours) - 1, 0), 1) as predicted_hours
    from predicted

),

-- typical model error (RMSE on the log scale, from the 20% held-out split).
-- A request is unusual when it is several typical errors slower than predicted.
model_error as (

    select sqrt(mean_squared_error) as rmse_log
    from ml.evaluate(model {{ ml_model_name('closing_time_model') }})

),

residuals as (

    select
        c.*,
        round(ln(1 + c.observed_hours) - c.predicted_log_hours, 3)                as log_residual,
        round(safe_divide(ln(1 + c.observed_hours) - c.predicted_log_hours, e.rmse_log), 2) as residual_z
    from compared c
    cross join model_error e

)

select
    * except (predicted_log_hours),
    round(safe_divide(observed_hours, greatest(predicted_hours, 0.5)), 2) as slowness_ratio,
    round(observed_hours - predicted_hours, 1)                           as extra_hours,
    coalesce(
        residual_z >= {{ var('ml_slow_z') }}
        and observed_hours - predicted_hours >= {{ var('ml_slow_min_extra_hours') }},
        false
    )                                                                     as is_ml_alert,
    if(residual_z >= {{ var('ml_slow_z') }} + 1, 'HIGH', 'MEDIUM')        as severity,
    coalesce(observed_hours > type_p90_hours, false)                     as rule_over_p90_flag
from residuals
