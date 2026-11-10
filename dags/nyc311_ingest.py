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

### Which days a run extracts

NYC Open Data publishes a day's records gradually; a day is complete about
two days later. So each run re-extracts a window of `NYC311_LOOKBACK_DAYS`
days (default 4) ending `NYC311_LAG_DAYS` before the run date (default:
yesterday, NYC time).

Every day therefore gets re-pulled by several consecutive runs. Loads
overwrite only that day's partition, so each pull replaces the previous,
less complete one, and any run can be cleared and re-run safely.
"""

from datetime import timedelta

import pendulum
from airflow.sdk import dag, task
from airflow.timetables.trigger import CronTriggerTimetable

NYC_TZ = "America/New_York"


def _target_dates(logical_date, dag_run):
    """NYC calendar dates this run should extract, oldest first."""
    from include.nyc311.config import NYC311_LAG_DAYS, NYC311_LOOKBACK_DAYS

    ts = logical_date or dag_run.run_after
    newest = (pendulum.instance(ts).in_timezone(NYC_TZ) - timedelta(days=NYC311_LAG_DAYS)).date()
    return [newest - timedelta(days=i) for i in range(NYC311_LOOKBACK_DAYS - 1, -1, -1)]


@dag(
    dag_id="nyc311_ingest",
    # 08:00 New York time every day.
    schedule=CronTriggerTimetable("0 8 * * *", timezone=NYC_TZ),
    start_date=pendulum.datetime(2026, 7, 2, tz=NYC_TZ),
    # History is loaded with scripts/load_history.py or a UI/CLI backfill.
    # With catchup off, unpausing schedules only the latest run instead of
    # every day since start_date.
    catchup=False,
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
    def extract_to_gcs(stream: str, logical_date=None, dag_run=None) -> list[dict]:
        """Call the API for each day in the window and write raw NDJSON to GCS."""
        from include.nyc311 import config
        from include.nyc311.api_client import _build_session, fetch_day
        from include.nyc311.gcs_utils import blob_path, upload_ndjson
        from include.nyc311.transform import to_ndjson, to_raw_records

        session = _build_session(config.NYC311_APP_TOKEN)
        credentials = config.get_credentials()
        loaded_at = pendulum.now("UTC").to_iso8601_string()

        metas = []
        for run_date in _target_dates(logical_date, dag_run):
            rows = fetch_day(config.STREAMS[stream], run_date, session=session)
            records = to_raw_records(rows, stream, run_date, loaded_at)
            gcs_uri = upload_ndjson(
                to_ndjson(records),
                bucket_name=config.GCS_BUCKET,
                path=blob_path(stream, run_date),
                project=config.GCP_PROJECT,
                credentials=credentials,
            )
            print(f"[{stream}] {run_date}: {len(records)} rows -> {gcs_uri}")
            metas.append(
                {
                    "stream": stream,
                    "run_date": run_date.isoformat(),
                    "gcs_uri": gcs_uri,
                    "row_count": len(records),
                }
            )

        # XCom carries only metadata, never the data itself.
        return metas

    @task
    def load_to_bigquery(metas: list[dict]) -> int:
        """Point BigQuery at each GCS file; Python never touches the rows."""
        from datetime import date

        from include.nyc311 import config
        from include.nyc311.bq_utils import load_partition

        credentials = config.get_credentials()
        total = 0
        for meta in metas:
            loaded = load_partition(
                gcs_uri=meta["gcs_uri"],
                table_id=config.raw_table_id(meta["stream"]),
                run_date=date.fromisoformat(meta["run_date"]),
                project=config.GCP_PROJECT,
                location=config.BQ_LOCATION,
                credentials=credentials,
            )
            print(f"[{meta['stream']}] {meta['run_date']}: loaded {loaded} rows into BigQuery")
            total += loaded
        return total

    for stream in ("created", "updated"):
        metas = extract_to_gcs.override(task_id=f"extract_{stream}")(stream=stream)
        load_to_bigquery.override(task_id=f"load_{stream}")(metas)


nyc311_ingest()
