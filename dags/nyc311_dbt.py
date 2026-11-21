"""
## NYC 311 dbt transformations (via Cosmos)

Runs the dbt project in `dbt/` as an Airflow DAG with astronomer-cosmos,
the same pattern as the course's in-class project. Each dbt model and its
tests become Airflow tasks, wired automatically from `ref()` / `source()`.

The dbt project is read from dbt/ beside dags/ (Cloud Shell, the deploy
check) or from the copy in the image at /usr/local/airflow/dbt (Astro, where
DAG Deploy ships dags/ without dbt/). Changes to dbt/ therefore reach Astro
through a full `astro deploy` (image + DAGs), not a DAG-only deploy.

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
from cosmos import DbtDag, ExecutionConfig, ExecutionMode, ProfileConfig, ProjectConfig, RenderConfig

NYC_TZ = "America/New_York"
IMAGE_DBT_PROJECT = Path("/usr/local/airflow/dbt")


def _find_dbt_project() -> Path:
    """The dbt project next to dags/ if present, else the copy built into the image.

    With DAG Deploy, Astro ships dags/ as a separate versioned bundle under
    /tmp/airflow/dag_bundles/..., which does not contain dbt/. The whole repo,
    dbt/ included, is still built into the image at /usr/local/airflow, a path
    that exists both when the DAG is parsed and when its tasks run.
    """
    beside_dags = (Path(__file__).parent / "../dbt").resolve()
    for path in (beside_dags, IMAGE_DBT_PROJECT):
        if (path / "dbt_project.yml").is_file():
            return path
    return IMAGE_DBT_PROJECT


DBT_PROJECT_PATH = _find_dbt_project()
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
    # Tests that ref() several models (e.g. tests/assert_*.sql) run as their own
    # task once every parent is built. Without this, Cosmos runs them inside the
    # first parent's test task, before the other parents exist, and they fail.
    render_config=RenderConfig(should_detach_multiple_parents_tests=True),
    # 09:00 New York time, an hour after nyc311_ingest.
    schedule=CronTriggerTimetable("0 9 * * *", timezone=NYC_TZ),
    start_date=pendulum.datetime(2026, 11, 1, tz=NYC_TZ),
    catchup=False,
    max_active_runs=1,
    # Each Cosmos task is its own dbt process that parses the whole project.
    # Five at once ran the Astro worker out of memory (tasks failed with no
    # log), so run at most two dbt tasks at a time.
    max_active_tasks=2,
    default_args={"owner": "team9", "retries": 2, "retry_delay": timedelta(minutes=5)},
    doc_md=__doc__,
    tags=["nyc311", "dbt", "transform"],
)
