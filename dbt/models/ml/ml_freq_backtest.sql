-- How accurate is the frequency model on days it has NOT seen?
-- The pre-hook trains freq_arima_backtest without the last ml_backtest_days
-- days; here it forecasts those days, next to what actually happened and a
-- simple guess for comparison ("same weekday, last week before the cutoff").
-- One row per series per held-out day.

{{ config(pre_hook="{{ train_freq_backtest_model() }}") }}

{% set holdout = var('ml_backtest_days') %}

with training as (

    select * from {{ ref('ml_freq_training') }}

),

cutoff as (

    select date_sub(max(complaint_date), interval {{ holdout }} day) as train_end
    from training

),

forecast as (

    select
        series_id,
        date(forecast_timestamp)                 as complaint_date,
        forecast_value,
        prediction_interval_lower_bound          as lower_bound,
        prediction_interval_upper_bound          as upper_bound
    from ml.forecast(
        model {{ ml_model_name('freq_arima_backtest') }},
        struct({{ holdout }} as horizon, 0.95 as confidence_level)
    )

),

held_out as (

    select
        t.series_id,
        t.borough,
        t.complaint_type,
        t.complaint_date,
        t.complaint_count as actual_count,
        -- same weekday in the last week the model saw
        date_sub(
            t.complaint_date,
            interval 7 * div(date_diff(t.complaint_date, c.train_end, day) + 6, 7) day
        ) as naive_date
    from training t
    cross join cutoff c
    where t.complaint_date > c.train_end

)

select
    h.series_id,
    h.borough,
    h.complaint_type,
    h.complaint_date,
    h.actual_count,
    round(greatest(f.forecast_value, 0), 1)              as forecast_count,
    round(greatest(f.lower_bound, 0), 1)                 as lower_bound,
    round(f.upper_bound, 1)                              as upper_bound,
    h.actual_count between f.lower_bound and f.upper_bound as inside_range,
    n.complaint_count                                    as naive_count
from held_out h
inner join forecast f
    on h.series_id = f.series_id
   and h.complaint_date = f.complaint_date
left join training n
    on h.series_id = n.series_id
   and h.naive_date = n.complaint_date
