"""
## NYC 311 GenAI weekly summary

Phase 3 (GenAI): once a week, Gemini writes a short briefing of the latest
complete week of 311 data, and the pipeline stores it in BigQuery for the
dashboard.

    marts + ml_warnings --(SQL)--> weekly metrics --(Gemini)--> nyc311_genai.weekly_summary

| task               | what it does                                                     |
|--------------------|------------------------------------------------------------------|
| `collect_metrics`  | aggregates this week vs. last week from the marts (no LLM)       |
| `generate_summary` | Gemini + Pydantic response schema -> headline, findings, watch list |
| `write_summary`    | replaces that week's row in `nyc311_genai.weekly_summary`        |

The week is the 7 days ending on the marts' reporting cutoff date (the latest
complete day, see dbt/macros/as_of_date.sql). To rebuild an older week, trigger
the DAG with the `week_end` param set (YYYY-MM-DD).

Runs Mondays at 12:00 New York time, after `nyc311_ingest` (08:00) and
`nyc311_dbt` (09:00) have refreshed the marts. Details in
include/nyc311/genai_summary.py.
"""

from datetime import date, timedelta

import pendulum
from airflow.sdk import Param, dag, task
from airflow.timetables.trigger import CronTriggerTimetable

NYC_TZ = "America/New_York"


@dag(
    dag_id="nyc311_genai_summary",
    schedule=CronTriggerTimetable("0 12 * * 1", timezone=NYC_TZ),
    start_date=pendulum.datetime(2026, 11, 30, tz=NYC_TZ),
    catchup=False,
    max_active_runs=1,
    params={
        "week_end": Param(
            None,
            type=["null", "string"],
            description="Optional YYYY-MM-DD. Empty = the marts' latest complete day.",
        )
    },
    default_args={"owner": "team9", "retries": 2, "retry_delay": timedelta(minutes=5)},
    doc_md=__doc__,
    tags=["nyc311", "genai", "summary"],
)
def nyc311_genai_summary():
    @task
    def collect_metrics(params=None) -> dict:
        from google.cloud import bigquery

        from include.nyc311 import genai_summary as gs
        from include.nyc311.config import BQ_LOCATION, GCP_PROJECT, get_credentials

        client = bigquery.Client(project=GCP_PROJECT, credentials=get_credentials(), location=BQ_LOCATION)
        week_end_param = (params or {}).get("week_end")
        week_end = date.fromisoformat(week_end_param) if week_end_param else gs.latest_cutoff(client, GCP_PROJECT)
        metrics = gs.collect_metrics(client, GCP_PROJECT, week_end)
        print(f"Collected metrics for {metrics['week_start']} to {metrics['week_end']}")
        return metrics

    @task
    def generate_summary(metrics: dict) -> dict:
        from include.nyc311 import genai_summary as gs
        from include.nyc311.config import GCP_PROJECT, get_credentials

        creds = get_credentials()
        if creds is not None:  # service-account key: Vertex AI needs the cloud-platform scope
            creds = creds.with_scopes(["https://www.googleapis.com/auth/cloud-platform"])
        summary = gs.generate_summary(metrics, GCP_PROJECT, credentials=creds)
        print(summary.model_dump_json(indent=2))  # visible in the task log
        return gs.summary_row(summary, metrics)

    @task
    def write_summary(row: dict) -> str:
        from google.cloud import bigquery

        from include.nyc311 import genai_summary as gs
        from include.nyc311.config import BQ_LOCATION, GCP_PROJECT, get_credentials

        client = bigquery.Client(project=GCP_PROJECT, credentials=get_credentials(), location=BQ_LOCATION)
        table_id = gs.write_summary(client, GCP_PROJECT, BQ_LOCATION, row)
        print(f"Wrote week ending {row['week_end']} to {table_id}")
        return table_id

    write_summary(generate_summary(collect_metrics()))


nyc311_genai_summary()
