"""BigQuery access for the dashboard.

Which tables it reads is set by environment variables, so the same app works
on the team tables and on your own dev copies:

    GCP_PROJECT   default ba882-team9-fall26
    ML_DATASET    default nyc311_ml       (e.g. dev_parthvi_ml while developing)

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
