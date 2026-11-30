"""BigQuery access for the dashboard.

Which tables it reads is set by environment variables, so the same app works
on the team tables and on your own dev copies:

    GCP_PROJECT   default ba882-team9-fall26
    ML_DATASET    default nyc311_ml       (e.g. dev_parthvi_ml while developing)

Credentials: your gcloud login (Cloud Shell) or Application Default Credentials.
Results are cached for an hour; the pipeline only refreshes once a day.
"""
import os

import pandas as pd
import streamlit as st
from google.cloud import bigquery

PROJECT = os.getenv("GCP_PROJECT", "ba882-team9-fall26")
ML_DATASET = os.getenv("ML_DATASET", "nyc311_ml")
LOCATION = "us-central1"
CACHE_SECONDS = 3600


def table(name: str) -> str:
    return f"`{PROJECT}.{ML_DATASET}.{name}`"


@st.cache_resource(show_spinner=False)
def _client() -> bigquery.Client:
    return bigquery.Client(project=PROJECT, location=LOCATION)


@st.cache_data(ttl=CACHE_SECONDS, show_spinner=False)
def _query(sql: str, params: tuple = ()) -> pd.DataFrame:
    """params: tuple of (name, bigquery type, value), hashable for the cache."""
    config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter(n, t, v) for n, t, v in params]
    )
    return _client().query(sql, job_config=config).to_dataframe()


def load_warnings() -> pd.DataFrame:
    """Every row of ml_warnings (the last ml_warning_days of warnings)."""
    df = _query(f"select * from {table('ml_warnings')}")
    df["warning_date"] = pd.to_datetime(df["warning_date"]).dt.date
    df["reporting_cutoff_date"] = pd.to_datetime(df["reporting_cutoff_date"]).dt.date
    return df


def load_series(borough: str, complaint_type: str) -> pd.DataFrame:
    """Full daily history of one borough x complaint type, with the model's range."""
    df = _query(
        f"""
        select complaint_date, complaint_count, expected_count, lower_bound, upper_bound,
               is_ml_alert, rule_alert_flag
        from {table('ml_freq_anomalies')}
        where borough = @borough and complaint_type = @complaint_type
        order by complaint_date
        """,
        (("borough", "STRING", borough), ("complaint_type", "STRING", complaint_type)),
    )
    df["complaint_date"] = pd.to_datetime(df["complaint_date"])
    return df


def load_agreement(days: int) -> pd.DataFrame:
    """How often the models and the simple rules flag the same thing, last `days` days."""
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


def load_model_quality() -> tuple[pd.DataFrame, pd.DataFrame]:
    evaluation = _query(f"select * from {table('ml_closing_evaluation')}")
    importance = _query(
        f"select feature, attribution from {table('ml_closing_feature_importance')} order by attribution desc"
    )
    return evaluation, importance
