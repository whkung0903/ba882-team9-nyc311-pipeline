-- One row per borough x complaint type x day, scored by the ARIMA_PLUS model.
-- The pre-hook retrains the model (freq_arima_model) on ml_freq_training,
-- then ML.DETECT_ANOMALIES marks days outside the model's expected range.
-- Also carries the rule-based alert from fct_daily_alerts so the two methods
-- can be compared (agreement column).

{{ config(pre_hook="{{ train_freq_model() }}") }}

with detected as (

    select
        series_id,
        date(complaint_date) as complaint_date,
        is_anomaly,
        lower_bound,
        upper_bound,
        anomaly_probability
    from ml.detect_anomalies(
        model {{ ml_model_name('freq_arima_model') }},
        struct({{ var('ml_anomaly_prob_threshold') }} as anomaly_prob_threshold)
    )

),

training as (

    select * from {{ ref('ml_freq_training') }}

),

rule_alerts as (

    select
        complaint_date,
        borough,
        complaint_type,
        alert_flag,
        historical_median,
        top_address
    from {{ ref('fct_daily_alerts') }}

),

scored as (

    select
        t.complaint_date,
        t.borough,
        t.complaint_type,
        t.series_id,
        t.complaint_count,
        round(greatest(0, (d.lower_bound + d.upper_bound) / 2), 1) as expected_count,
        round(greatest(0, d.lower_bound), 1)                     as lower_bound,
        round(d.upper_bound, 1)                                  as upper_bound,
        round(d.anomaly_probability, 4)                          as anomaly_probability,
        coalesce(d.is_anomaly, false)                            as is_anomaly,
        case
            when not coalesce(d.is_anomaly, false) then 'NORMAL'
            when t.complaint_count > d.upper_bound then 'SPIKE'
            when t.complaint_count < d.lower_bound then 'DROP'
            else 'NORMAL'
        end                                                      as direction,
        coalesce(r.alert_flag, false)                            as rule_alert_flag,
        r.historical_median                                      as rule_historical_median,
        r.top_address
    from training t
    left join detected d
        on t.series_id = d.series_id
       and t.complaint_date = d.complaint_date
    left join rule_alerts r
        on t.complaint_date = r.complaint_date
       and t.borough = r.borough
       and t.complaint_type = r.complaint_type

)

select
    *,
    (direction = 'SPIKE' and complaint_count >= {{ var('ml_min_spike_count') }}) as is_ml_alert,
    case
        when direction = 'SPIKE' and complaint_count >= {{ var('ml_min_spike_count') }} and rule_alert_flag then 'BOTH'
        when direction = 'SPIKE' and complaint_count >= {{ var('ml_min_spike_count') }} then 'ML_ONLY'
        when rule_alert_flag then 'RULE_ONLY'
        else 'NEITHER'
    end as agreement
from scored
