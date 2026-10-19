"""The extraction window each run covers (requires Airflow to import the DAG module)."""

import importlib.util
from datetime import date
from pathlib import Path

import pendulum

_spec = importlib.util.spec_from_file_location(
    "nyc311_ingest", Path(__file__).parents[2] / "dags" / "nyc311_ingest.py"
)
_dag_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_dag_module)


def test_window_is_four_days_ending_yesterday_nyc_time():
    run = pendulum.datetime(2026, 10, 16, 8, tz="America/New_York")
    assert _dag_module._target_dates(run, None) == [
        date(2026, 10, 12),
        date(2026, 10, 13),
        date(2026, 10, 14),
        date(2026, 10, 15),
    ]


def test_utc_logical_date_is_converted_to_nyc_day():
    # 01:00 UTC on 10/16 is still 10/15 evening in New York.
    run = pendulum.datetime(2026, 10, 16, 1, tz="UTC")
    assert _dag_module._target_dates(run, None)[-1] == date(2026, 10, 14)
