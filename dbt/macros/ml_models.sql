{#
    BigQuery ML training statements, run as pre-hooks of the models in models/ml.

    dbt has no built-in "BQML model" materialization, so each output model
    retrains its model in a pre-hook (CREATE OR REPLACE MODEL) and then selects
    the model's results. The model object lives in the same dataset as the
    output table, e.g. dev_parthvi_ml.freq_arima_model.

    ref() is resolved at run time here, so the calling model also lists the
    training table in its SQL to keep the dbt lineage right.
#}

{% macro ml_model_name(name) -%}
    `{{ this.database }}`.`{{ this.schema }}`.`{{ name }}`
{%- endmacro %}


{#
    Frequency model: one ARIMA_PLUS time series per borough x complaint type.
    auto_arima picks (p, d, q) per series; weekly seasonality and US holidays
    are handled by the model, so Mondays and holidays are not flagged just for
    being Mondays or holidays.
#}
{% macro train_freq_model() %}
    create or replace model {{ ml_model_name('freq_arima_model') }}
    options (
        model_type                = 'ARIMA_PLUS',
        time_series_timestamp_col = 'complaint_date',
        time_series_data_col      = 'complaint_count',
        time_series_id_col        = 'series_id',
        data_frequency            = 'DAILY',
        holiday_region            = 'US',
        auto_arima                = true,
        auto_arima_max_order      = 5,
        horizon                   = 14,
        clean_spikes_and_dips     = true,
        decompose_time_series     = true
    ) as
    select series_id, complaint_date, complaint_count
    from {{ ref('ml_freq_training') }}
{% endmacro %}


{#
    Backtest of the frequency model: the same ARIMA_PLUS setup, trained WITHOUT
    the last ml_backtest_days days, so its forecast for those days can be
    compared with what actually happened (ml_freq_backtest).
#}
{% macro train_freq_backtest_model() %}
    create or replace model {{ ml_model_name('freq_arima_backtest') }}
    options (
        model_type                = 'ARIMA_PLUS',
        time_series_timestamp_col = 'complaint_date',
        time_series_data_col      = 'complaint_count',
        time_series_id_col        = 'series_id',
        data_frequency            = 'DAILY',
        holiday_region            = 'US',
        auto_arima                = true,
        auto_arima_max_order      = 5,
        horizon                   = {{ var('ml_backtest_days') }},
        clean_spikes_and_dips     = true,
        decompose_time_series     = true
    ) as
    select series_id, complaint_date, complaint_count
    from {{ ref('ml_freq_training') }}
    where complaint_date <= (
        select date_sub(max(complaint_date), interval {{ var('ml_backtest_days') }} day)
        from {{ ref('ml_freq_training') }}
    )
{% endmacro %}


{#
    Features for the closing-time model: only what is known when a request is
    created. Used by both the training table and the scoring query so the two
    can never drift apart.
#}
{% macro closing_features() %}
        complaint_type,
        complaint_category,
        coalesce(agency, 'UNKNOWN')                    as agency,
        coalesce(nullif(upper(trim(borough)), ''), 'UNSPECIFIED') as borough,
        coalesce(channel, 'UNKNOWN')                   as channel,
        coalesce(location_type, 'UNKNOWN')             as location_type,
        coalesce(address_type, 'UNKNOWN')              as address_type,
        coalesce(day_type, 'UNKNOWN')                  as day_type,
        is_holiday,
        created_hour,
        extract(dayofweek from created_date)           as created_dow
{% endmacro %}


{#
    Closing-time model: boosted trees predicting log(1 + resolution hours) from
    what is known when the request is created. Log scale because closing times
    are very skewed (minutes to months); a residual on the log scale is a ratio
    ("3x slower than expected"), which is how the warnings are phrased.
#}
{% macro train_closing_model() %}
    create or replace model {{ ml_model_name('closing_time_model') }}
    options (
        model_type                = 'BOOSTED_TREE_REGRESSOR',
        input_label_cols          = ['log_resolution_hours'],
        data_split_method         = 'RANDOM',
        data_split_eval_fraction  = 0.2,
        booster_type              = 'GBTREE',
        tree_method               = 'HIST',
        max_iterations            = 30,
        early_stop                = true,
        min_rel_progress          = 0.005,
        learn_rate                = 0.1,
        max_tree_depth            = 6,
        subsample                 = 0.8,
        l2_reg                    = 1.0,
        enable_global_explain     = true
    ) as
    select * except (request_id)
    from {{ ref('ml_closing_training') }}
{% endmacro %}


{#
    Alternative closing-time models, trained only for the model comparison
    (ml_model_comparison): same training rows and features as the boosted
    tree, so the comparison is fair.
#}
{% macro train_closing_alternative(model_type, name) %}
    create or replace model {{ ml_model_name(name) }}
    options (
        model_type               = '{{ model_type }}',
        input_label_cols         = ['log_resolution_hours'],
        data_split_method        = 'RANDOM',
        data_split_eval_fraction = 0.2
        {%- if model_type == 'RANDOM_FOREST_REGRESSOR' %},
        num_parallel_tree        = 30,
        max_tree_depth           = 8,
        subsample                = 0.8,
        tree_method              = 'HIST'
        {%- elif model_type == 'LINEAR_REG' %},
        l2_reg                   = 1.0
        {%- endif %}
    ) as
    select * except (request_id)
    from {{ ref('ml_closing_training') }}
{% endmacro %}


{#
    Fair closing-time test (ml_closing_fair_test): fresh copies of each model,
    trained only on requests well before the test month, so no model has seen
    the requests it is scored on. Boosted-tree settings match the live model.
#}
{% macro train_fair_test_model(model_type, name) %}
    create or replace model {{ ml_model_name(name) }}
    options (
        model_type               = '{{ model_type }}',
        input_label_cols         = ['log_resolution_hours'],
        data_split_method        = 'RANDOM',
        data_split_eval_fraction = 0.2
        {%- if model_type == 'BOOSTED_TREE_REGRESSOR' %},
        booster_type             = 'GBTREE',
        tree_method              = 'HIST',
        max_iterations           = 30,
        early_stop               = true,
        min_rel_progress         = 0.005,
        learn_rate               = 0.1,
        max_tree_depth           = 6,
        subsample                = 0.8,
        l2_reg                   = 1.0
        {%- elif model_type == 'RANDOM_FOREST_REGRESSOR' %},
        num_parallel_tree        = 30,
        max_tree_depth           = 8,
        subsample                = 0.8,
        tree_method              = 'HIST'
        {%- elif model_type == 'LINEAR_REG' %},
        l2_reg                   = 1.0
        {%- endif %}
    ) as
    select * except (request_id, split, created_date)
    from {{ ref('ml_fair_test_rows') }}
    where split = 'train'
{% endmacro %}
