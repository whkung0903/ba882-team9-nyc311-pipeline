"""
## NYC 311 dbt transformations (via Cosmos)

Runs the dbt project in `dbt/` as an Airflow DAG with astronomer-cosmos,
the same pattern as the course's in-class project. Each dbt model and its
tests become Airflow tasks, wired automatically from `ref()` / `source()`.

Runs daily at 09:00 New York time, one hour after `nyc311_ingest` (08:00)
has loaded the raw tables, and writes to the shared `nyc311_*` datasets.

dbt runs from its own virtualenv so its dependencies never clash with
Airflow's (see the Dockerfile):
- Astro: /usr/local/airflow/dbt_venv/bin/dbt (the default below)
- Cloud Shell standalone: the `dbt` on your PATH, or DBT_EXECUTABLE_PATH if set

Credentials: the profile's `dev` target uses oauth, which on Astro picks up the
Deployment's Workload Identity and in Cloud Shell your gcloud login.
"""

import os
import shutil
from datetime import timedelta
from pathlib import Path

import pendulum
from airflow.timetables.trigger import CronTriggerTimetable
from cosmos import DbtDag, ExecutionConfig, ExecutionMode, ProfileConfig, ProjectConfig

NYC_TZ = "America/New_York"
DBT_PROJECT_PATH = (Path(__file__).parent / "../dbt").resolve()
ASTRO_DBT = "/usr/local/airflow/dbt_venv/bin/dbt"


def _find_dbt() -> str:
    """First dbt executable that exists: DBT_EXECUTABLE_PATH, Astro's venv, then PATH.

    Reads os.environ directly: Astro's DAG integrity check patches os.getenv to
    return fake values such as MOCKED_DBT_EXECUTABLE_PATH_VALUE.
    """
    candidates = [os.environ.get("DBT_EXECUTABLE_PATH"), ASTRO_DBT, shutil.which("dbt")]
    for path in candidates:
        if path and os.path.isfile(os.path.expanduser(path)):
            return os.path.expanduser(path)
    return ASTRO_DBT


DBT_EXECUTABLE = _find_dbt()

nyc311_dbt = DbtDag(
    dag_id="nyc311_dbt",
    project_config=ProjectConfig(dbt_project_path=DBT_PROJECT_PATH),
    profile_config=ProfileConfig(
        profile_name="nyc311",
        target_name="dev",
        profiles_yml_filepath=DBT_PROJECT_PATH / "profiles.yml",
    ),
    execution_config=ExecutionConfig(
        execution_mode=ExecutionMode.LOCAL,
        dbt_executable_path=DBT_EXECUTABLE,
    ),
    # 09:00 New York time, an hour after nyc311_ingest.
    schedule=CronTriggerTimetable("0 9 * * *", timezone=NYC_TZ),
    start_date=pendulum.datetime(2026, 11, 1, tz=NYC_TZ),
    catchup=False,
    max_active_runs=1,
    default_args={"owner": "team9", "retries": 2, "retry_delay": timedelta(minutes=5)},
    doc_md=__doc__,
    tags=["nyc311", "dbt", "transform"],
)
