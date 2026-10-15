"""
## NYC 311 daily ingestion

Extracts NYC 311 Service Requests (Socrata dataset `erm2-nwe9`) and lands
them in BigQuery, following the course's EtLT pattern:

    NYC Open Data API --(Airflow)--> GCS raw JSON --(Airflow)--> BigQuery raw --(dbt)--> models

Two streams run in parallel each day:

| stream    | filters on                       | why                                      |
|-----------|----------------------------------|------------------------------------------|
| `created` | `created_date`                   | new requests opened that day             |
| `updated` | `resolution_action_updated_date` | status/resolution changes on older cases |

Each run extracts the day `NYC311_LAG_DAYS` before the run date (default:
yesterday, NYC time). Loads overwrite only that day's partition, so any
run can be cleared and re-run safely.
"""

import os
from datetime import timedelta

import pendulum
from airflow.sdk import dag, task
from airflow.timetables.trigger import CronTriggerTimetable

NYC_TZ = "America/New_York"


def _target_date(logical_date, dag_run):
    """NYC calendar date this run should extract."""
    from include.nyc311.config import NYC311_LAG_DAYS

    ts = logical_date or dag_run.run_after
    return (pendulum.instance(ts).in_timezone(NYC_TZ) - timedelta(days=NYC311_LAG_DAYS)).date()


@dag(
    dag_id="nyc311_ingest",
    # 08:00 New York time every day.
    schedule=CronTriggerTimetable("0 8 * * *", timezone=NYC_TZ),
    # First run extracts 2026-07-01; catchup backfills from there.
    start_date=pendulum.datetime(2026, 7, 2, tz=NYC_TZ),
    catchup=True,
    max_active_runs=2,
    default_args={
        "owner": "team9",
        "retries": 3,
        "retry_delay": timedelta(minutes=5),
    },
    doc_md=__doc__,
    tags=["nyc311", "ingestion"],
)
def nyc311_ingest():
    @task
    def extract_to_gcs(stream: str, logical_date=None, dag_run=None) -> dict:
        """Call the API for one day and write raw NDJSON to GCS."""
        from include.nyc311 import config
        from include.nyc311.api_client import fetch_day
        from include.nyc311.gcs_utils import blob_path, upload_ndjson
        from include.nyc311.transform import to_ndjson, to_raw_records

        run_date = _target_date(logical_date, dag_run)
        rows = fetch_day(config.STREAMS[stream], run_date, app_token=config.NYC311_APP_TOKEN)

        loaded_at = pendulum.now("UTC").to_iso8601_string()
        records = to_raw_records(rows, stream, run_date, loaded_at)
        gcs_uri = upload_ndjson(
            to_ndjson(records),
            bucket_name=config.GCS_BUCKET,
            path=blob_path(stream, run_date),
            project=config.GCP_PROJECT,
            credentials=config.get_credentials(),
        )
        print(f"[{stream}] {run_date}: {len(records)} rows -> {gcs_uri}")

        # XCom carries only metadata, never the data itself.
        return {
            "stream": stream,
            "run_date": run_date.isoformat(),
            "gcs_uri": gcs_uri,
            "row_count": len(records),
        }

    @task
    def load_to_bigquery(meta: dict) -> int:
        """Point BigQuery at the GCS file; Python never touches the rows."""
        from datetime import date

        from include.nyc311 import config
        from include.nyc311.bq_utils import load_partition

        loaded = load_partition(
            gcs_uri=meta["gcs_uri"],
            table_id=config.raw_table_id(meta["stream"]),
            run_date=date.fromisoformat(meta["run_date"]),
            project=config.GCP_PROJECT,
            location=config.BQ_LOCATION,
            credentials=config.get_credentials(),
        )
        print(f"[{meta['stream']}] {meta['run_date']}: loaded {loaded} rows into BigQuery")
        return loaded

    for stream in ("created", "updated"):
        meta = extract_to_gcs.override(task_id=f"extract_{stream}")(stream=stream)
        load_to_bigquery.override(task_id=f"load_{stream}")(meta)


nyc311_ingest()
