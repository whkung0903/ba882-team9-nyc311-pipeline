"""BigQuery access for the dashboard.

Which tables it reads is set by environment variables, so the same app works
on the team tables and on your own dev copies:

    GCP_PROJECT   default ba882-team9-fall26
    ML_DATASET    default nyc311_ml       (e.g. dev_parthvi_ml while developing)
    GENAI_DATASET default nyc311_genai    (weekly GenAI summary, dags/nyc311_genai_summary.py)

Credentials: your gcloud login (Cloud Shell) or Application Default Credentials.
Results are cached for an hour; the pipeline only refreshes once a day.
"""
import math
import os

import pandas as pd
import streamlit as st
from google.cloud import bigquery

PROJECT = os.getenv("GCP_PROJECT", "ba882-team9-fall26")
ML_DATASET = os.getenv("ML_DATASET", "nyc311_ml")
GENAI_DATASET = os.getenv("GENAI_DATASET", "nyc311_genai")
LOCATION = "us-central1"
CACHE_SECONDS = 3600

# thresholds the slow-request slider can show (residual_z, see docs/ml-anomaly-detection.md)
Z_STEPS = [1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
MIN_EXTRA_HOURS = 24


def table(name: str) -> str:
    return f"`{PROJECT}.{ML_DATASET}.{name}`"


@st.cache_resource(show_spinner=False)
def _client() -> bigquery.Client:
    return bigquery.Client(project=PROJECT, location=LOCATION)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner="Loading from BigQuery…")
def _query(sql: str, params: tuple = ()) -> pd.DataFrame:
    """params: tuple of (name, bigquery type, value), hashable for the cache."""
    config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter(n, t, v) for n, t, v in params]
    )
    return _client().query(sql, job_config=config).to_dataframe()


def _to_date(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s).dt.date


def load_warnings() -> pd.DataFrame:
    """Every row of ml_warnings (the last ml_warning_days of warnings)."""
    df = _query(f"select * from {table('ml_warnings')}")
    df["warning_date"] = _to_date(df["warning_date"])
    df["reporting_cutoff_date"] = _to_date(df["reporting_cutoff_date"])
    for col in ("latitude", "longitude"):  # older builds of ml_warnings had no coordinates
        if col not in df:
            df[col] = float("nan")
    return df


def load_series(borough: str, complaint_type: str) -> pd.DataFrame:
    """Full daily history of one borough x complaint type, with the model's range."""
    df = _query(
        f"""
        select complaint_date, complaint_count, expected_count, lower_bound, upper_bound,
               anomaly_probability, rule_alert_flag
        from {table('ml_freq_anomalies')}
        where borough = @borough and complaint_type = @complaint_type
        order by complaint_date
        """,
        (("borough", "STRING", borough), ("complaint_type", "STRING", complaint_type)),
    )
    df["complaint_date"] = pd.to_datetime(df["complaint_date"])
    return df


def load_closing_sample(n: int = 4000) -> pd.DataFrame:
    """A random sample of scored requests for the predicted-vs-actual scatter."""
    return _query(
        f"""
        select complaint_type, agency, borough, is_open_as_of,
               observed_hours, predicted_hours, residual_z, extra_hours
        from {table('ml_closing_scores')}
        where observed_hours > 0 and predicted_hours > 0
        order by farm_fingerprint(cast(request_id as string))
        limit @n
        """,
        (("n", "INT64", n),),
    )


def load_threshold_counts() -> pd.DataFrame:
    """Exact number of slow-request warnings at each slider setting (all requests, not a sample)."""
    steps = ", ".join(str(z) for z in Z_STEPS)
    return _query(
        f"""
        select z, countif(residual_z >= z and extra_hours >= {MIN_EXTRA_HOURS}) as warnings,
               count(*) as requests
        from {table('ml_closing_scores')}, unnest([{steps}]) as z
        group by z order by z
        """
    )


def load_agreement(days: int) -> pd.DataFrame:
    """How often the models and the simple rules flag the same thing."""
    return _query(
        f"""
        with cutoff as (select max(complaint_date) as d from {table('ml_freq_anomalies')})
        select
            'Complaint spikes' as check_name,
            countif(agreement = 'BOTH')      as both_flag,
            countif(agreement = 'ML_ONLY')   as model_only,
            countif(agreement = 'RULE_ONLY') as rule_only
        from {table('ml_freq_anomalies')}, cutoff
        where complaint_date > date_sub(cutoff.d, interval @days day)
        union all
        select
            'Slow requests',
            countif(is_ml_alert and rule_over_p90_flag),
            countif(is_ml_alert and not rule_over_p90_flag),
            countif(rule_over_p90_flag and not is_ml_alert)
        from {table('ml_closing_scores')}
        """,
        (("days", "INT64", days),),
    )


def load_model_quality() -> tuple[pd.Series, pd.DataFrame]:
    evaluation = _query(f"select * from {table('ml_closing_evaluation')}")
    importance = _query(
        f"select feature, attribution from {table('ml_closing_feature_importance')} order by attribution desc"
    )
    return evaluation.iloc[0], importance


def rmse(evaluation: pd.Series) -> float:
    return math.sqrt(float(evaluation["mean_squared_error"]))


# ---- accuracy checks ----------------------------------------------------------
def load_backtest_summary() -> pd.Series:
    """Spike model on the 14 held-out days: typical % miss vs. a simple guess, and range coverage."""
    return _query(
        f"""
        select
            safe_divide(sum(abs(actual_count - forecast_count)), sum(actual_count)) as model_miss,
            safe_divide(sum(abs(actual_count - naive_count)), sum(actual_count))    as naive_miss,
            avg(if(inside_range, 1, 0))                                              as inside_range,
            count(distinct series_id)                                                as series,
            min(complaint_date) as first_day, max(complaint_date) as last_day
        from {table('ml_freq_backtest')}
        where naive_count is not null
        """
    ).iloc[0]


def load_backtest_series(borough: str, complaint_type: str) -> pd.DataFrame:
    df = _query(
        f"""
        select complaint_date, actual_count, forecast_count, lower_bound, upper_bound, naive_count, inside_range
        from {table('ml_freq_backtest')}
        where borough = @borough and complaint_type = @complaint_type
        order by complaint_date
        """,
        (("borough", "STRING", borough), ("complaint_type", "STRING", complaint_type)),
    )
    df["complaint_date"] = pd.to_datetime(df["complaint_date"])
    return df


def load_closing_accuracy() -> pd.Series:
    """Closing-time model on recent closed requests (created after its training window):
    share predicted within 2x, vs. simply guessing the type's typical (median) time."""
    return _query(
        f"""
        select
            avg(if(abs(ln(1 + observed_hours) - ln(1 + predicted_hours)) <= ln(2), 1, 0)) as model_within_2x,
            avg(if(abs(ln(1 + observed_hours) - ln(1 + type_p50_hours)) <= ln(2), 1, 0))  as guess_within_2x,
            count(*) as requests
        from {table('ml_closing_scores')}
        where not is_open_as_of and type_p50_hours is not null and observed_hours > 0
        """
    ).iloc[0]


def load_decomposition(borough: str, complaint_type: str) -> pd.DataFrame:
    """What ARIMA_PLUS learned for one series: trend, weekly pattern, holiday effect."""
    df = _query(
        f"""
        select date(time_series_timestamp) as complaint_date, time_series_data as actual,
               trend, seasonal_period_weekly as weekly, holiday_effect
        from ml.explain_forecast(model {table('freq_arima_model')}, struct(1 as horizon))
        where series_id = @series_id and time_series_type = 'history'
        order by complaint_date
        """,
        (("series_id", "STRING", f"{borough} | {complaint_type}"),),
    )
    df["complaint_date"] = pd.to_datetime(df["complaint_date"])
    return df


# ---- "try it" predictor -------------------------------------------------------
def load_predictor_options() -> tuple[pd.DataFrame, list[str]]:
    """The 40 most common complaint types, each with its usual agency/location, and the channels."""
    types = _query(
        f"""
        select
            complaint_type,
            any_value(complaint_category)                          as complaint_category,
            approx_top_count(agency, 1)[offset(0)].value           as agency,
            approx_top_count(location_type, 1)[offset(0)].value    as location_type,
            approx_top_count(address_type, 1)[offset(0)].value     as address_type,
            approx_quantiles(exp(log_resolution_hours) - 1, 2)[offset(1)] as typical_hours,
            count(*) as n
        from {table('ml_closing_training')}
        group by complaint_type
        order by n desc
        limit 40
        """
    )
    channels = _query(
        f"""
        select channel from {table('ml_closing_training')}
        group by channel order by count(*) desc limit 6
        """
    )["channel"].tolist()
    return types, channels


def predict_by_hour(row: dict) -> pd.DataFrame:
    """Model prediction for one request description, for every hour of the day."""
    params = (
        ("complaint_type", "STRING", row["complaint_type"]),
        ("complaint_category", "STRING", row["complaint_category"]),
        ("agency", "STRING", row["agency"]),
        ("borough", "STRING", row["borough"]),
        ("channel", "STRING", row["channel"]),
        ("location_type", "STRING", row["location_type"]),
        ("address_type", "STRING", row["address_type"]),
        ("day_type", "STRING", row["day_type"]),
        ("created_dow", "INT64", int(row["created_dow"])),
    )
    return _query(
        f"""
        select created_hour, greatest(exp(predicted_log_resolution_hours) - 1, 0) as predicted_hours
        from ml.predict(model {table('closing_time_model')}, (
            select @complaint_type as complaint_type, @complaint_category as complaint_category,
                   @agency as agency, @borough as borough, @channel as channel,
                   @location_type as location_type, @address_type as address_type,
                   @day_type as day_type, false as is_holiday, hour as created_hour,
                   @created_dow as created_dow
            from unnest(generate_array(0, 23)) as hour
        ))
        order by created_hour
        """,
        params,
    )


def load_model_comparison() -> pd.DataFrame:
    """Chosen models vs the alternatives we tested (dbt model ml_model_comparison, built on request)."""
    return _query(f"select * from {table('ml_model_comparison')}")


def load_fair_test() -> pd.DataFrame:
    """Fair closing-time test on an older, mostly closed month (dbt model ml_closing_fair_test)."""
    df = _query(f"select * from {table('ml_closing_fair_test')}")
    df["test_start"] = _to_date(df["test_start"])
    df["test_end"] = _to_date(df["test_end"])
    df["training_seconds"] = float("nan")
    return df


def load_weekly_summary() -> pd.Series | None:
    """Latest GenAI weekly briefing (nyc311_genai.weekly_summary), or None if there is none yet."""
    df = _query(
        f"""
        select week_start, week_end, headline, overview, key_findings, watch_list, model, generated_at
        from `{PROJECT}.{GENAI_DATASET}.weekly_summary`
        order by week_end desc, generated_at desc
        limit 1
        """
    )
    return None if df.empty else df.iloc[0]
