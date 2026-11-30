-- Why these two models? This table puts them next to the alternatives we
-- tested, all scored the same way on data they never saw.
--
-- Closing time (recent closed requests, created after the training window):
--   Boosted tree (chosen) vs linear regression vs random forest vs simply
--   guessing the type's typical (median) time.
--   within_2x   = share of requests predicted within 2x of the real time (higher is better)
--   typical_miss = typical prediction error as a factor, e.g. 2.1 = off by 2.1x (lower is better)
-- Complaint spikes (the 14 held-out days from ml_freq_backtest):
--   ARIMA_PLUS (chosen) vs "same weekday last week" vs "average of the same
--   weekday over the last 4 weeks".
--   typical_miss_pct = average gap from the actual daily count, as a share of it (lower is better)
--
-- Trains two extra BQML models, so it only builds on request:
--   dbt build -s ml_model_comparison --vars '{ml_compare_models: true}'

{{ config(
    enabled=var('ml_compare_models', false),
    pre_hook=[
        "{{ train_closing_alternative('LINEAR_REG', 'closing_linear_model') }}",
        "{{ train_closing_alternative('RANDOM_FOREST_REGRESSOR', 'closing_forest_model') }}",
    ],
) }}

-- depends_on: {{ ref('ml_closing_training') }}

{% set holdout = var('ml_backtest_days') %}

with eval_set as (

    select *
    from {{ ref('ml_closing_scores') }}
    where not is_open_as_of
      and observed_hours > 0
      and type_p50_hours is not null

),

linear as (

    select request_id, greatest(exp(predicted_log_resolution_hours) - 1, 0) as pred
    from ml.predict(model {{ ml_model_name('closing_linear_model') }}, (select * from eval_set))

),

forest as (

    select request_id, greatest(exp(predicted_log_resolution_hours) - 1, 0) as pred
    from ml.predict(model {{ ml_model_name('closing_forest_model') }}, (select * from eval_set))

),

closing_predictions as (

    select 'Boosted tree' as model, true as chosen, observed_hours, predicted_hours as pred from eval_set
    union all
    select 'Linear regression', false, e.observed_hours, l.pred
    from eval_set e join linear l on e.request_id = l.request_id
    union all
    select 'Random forest', false, e.observed_hours, f.pred
    from eval_set e join forest f on e.request_id = f.request_id
    union all
    select 'Typical time for the type', false, observed_hours, type_p50_hours from eval_set

),

training_seconds as (

    select 'Boosted tree' as model, sum(duration_ms) / 1000 as seconds
    from ml.training_info(model {{ ml_model_name('closing_time_model') }})
    union all
    select 'Linear regression', sum(duration_ms) / 1000
    from ml.training_info(model {{ ml_model_name('closing_linear_model') }})
    union all
    select 'Random forest', sum(duration_ms) / 1000
    from ml.training_info(model {{ ml_model_name('closing_forest_model') }})

),

closing_scores as (

    select
        'Closing time' as task,
        p.model,
        any_value(p.chosen) as chosen,
        avg(if(abs(ln(1 + p.observed_hours) - ln(1 + p.pred)) <= ln(2), 1, 0)) as within_2x,
        exp(avg(abs(ln(1 + p.observed_hours) - ln(1 + p.pred))))               as typical_miss,
        cast(null as float64)                                                  as typical_miss_pct,
        count(*)                                                               as rows_scored
    from closing_predictions p
    group by p.model

),

-- ---- complaint spikes ----------------------------------------------------------
backtest as (

    select * from {{ ref('ml_freq_backtest') }}

),

train_end as (

    select date_sub(max(complaint_date), interval {{ holdout }} day) as d
    from {{ ref('ml_freq_training') }}

),

four_week_avg as (

    select
        t.series_id,
        extract(dayofweek from t.complaint_date) as dow,
        avg(t.complaint_count)                   as avg4
    from {{ ref('ml_freq_training') }} t
    cross join train_end e
    where t.complaint_date <= e.d
      and t.complaint_date > date_sub(e.d, interval 28 day)
    group by 1, 2

),

spike_predictions as (

    select 'ARIMA_PLUS' as model, true as chosen, actual_count, forecast_count as pred from backtest
    union all
    select 'Same weekday last week', false, actual_count, naive_count from backtest where naive_count is not null
    union all
    select 'Average of last 4 weeks', false, b.actual_count, a.avg4
    from backtest b
    join four_week_avg a
      on b.series_id = a.series_id
     and extract(dayofweek from b.complaint_date) = a.dow

),

spike_scores as (

    select
        'Complaint spikes' as task,
        model,
        any_value(chosen) as chosen,
        cast(null as float64) as within_2x,
        cast(null as float64) as typical_miss,
        safe_divide(sum(abs(actual_count - pred)), sum(actual_count)) as typical_miss_pct,
        count(*) as rows_scored
    from spike_predictions
    group by model

)

select
    s.*,
    t.seconds as training_seconds,
    current_timestamp() as compared_at
from (select * from closing_scores union all select * from spike_scores) s
left join training_seconds t
    on s.task = 'Closing time' and s.model = t.model
