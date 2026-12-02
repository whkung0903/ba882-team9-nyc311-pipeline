# BA882 Team 9 — NYC 311 Pipeline

Daily pipeline over [NYC 311 Service Requests](https://data.cityofnewyork.us/d/erm2-nwe9)
to help 311 service-request controllers spot anomalies early and monitor trends
(request volume by type/area, time to close).

BA882 Deploying Analytics Pipelines, Boston University, Fall 2026.

## Architecture

```
NYC Open Data API ──(Airflow on Astro)──▶ GCS raw JSON ──(Airflow)──▶ BigQuery raw ──(dbt)──▶ staging ─▶ intermediate ─▶ marts ─▶ dashboard / ML
```

- **Orchestration:** Airflow on Astronomer (DAG `nyc311_ingest`, daily 08:00 NYC time, re-pulls the last 4 days; catchup off)
- **Landing zone:** `gs://team9-ba882-fall26-nyc311/nyc311/raw/service_requests_{created|updated}/date=YYYY-MM-DD/data.json`
- **Warehouse:** BigQuery, project `ba882-team9-fall26`, `us-central1`
  - `nyc311_raw` → `nyc311_staging` → `nyc311_intermediate` → `nyc311_marts`
- **Transformation:** dbt (`dbt/`), run on Astro by the `nyc311_dbt` DAG (Cosmos, daily 09:00 NYC time)
- **Dashboard:** Streamlit (`dashboard/`), hosted on Cloud Run (see `dashboard/README.md`)

### Why two extraction streams

311 requests change after they are opened. On a typical day there are ~11k new
requests but ~16k status/resolution updates, so pulling only by `created_date`
would miss most closures. The DAG pulls both:

| Stream | API filter | Raw table |
|---|---|---|
| created | `created_date` on the day | `nyc311_raw.service_requests_created` |
| updated | `resolution_action_updated_date` on the day | `nyc311_raw.service_requests_updated` |

dbt staging unions them and keeps the latest extracted state per `unique_key`.

### Why each run re-pulls several days

NYC Open Data publishes a day's 311 records gradually. On 2026-10-15, 10/13 was
complete (~11k created) while 10/14 had only 338 rows. So each run re-extracts the
last `NYC311_LOOKBACK_DAYS` (default 4) days, overwriting those days' partitions with
more complete data. The newest 1–2 days in the warehouse are therefore always partial;
dashboards and anomaly checks should treat them as provisional.

## Repository layout

```
dags/nyc311_ingest.py      Airflow DAG: extract → GCS → BigQuery (per stream)
dags/nyc311_dbt.py         Airflow DAG: runs and tests every dbt model (Cosmos)
include/nyc311/            API client, small-t transform, GCS + BigQuery helpers
dbt/                       dbt project (sources, staging, intermediate, marts, ml)
dashboard/                 Streamlit app (Warnings page; see dashboard/README.md)
docs/erd.md                Data model and open questions
docs/eda-guide.md          How to explore the data in BigQuery
docs/ml-anomaly-detection.md  How the ML anomaly models work (plain-language guide)
scripts/load_history.py    One-off historical load without Airflow
tests/                     Airflow DAG integrity tests
.env.example               Environment variable template
```

## Getting started (Cloud Shell)

1. **Clone and configure**
   ```bash
   git clone https://github.com/whkung0903/ba882-team9-nyc311-pipeline.git
   cd ba882-team9-nyc311-pipeline
   cp .env.example .env      # then edit .env with real values
   ```
   You need a service-account key at the path in `GOOGLE_APPLICATION_CREDENTIALS`
   and an NYC Open Data app token. Ask Grace; never commit either.

2. **Run Airflow locally (standalone mode)**
   ```bash
   astro dev start           # UI on port 8080 via Web Preview, admin / admin
   ```
   Turning the DAG on schedules only the latest run (catchup is off). Fill gaps with a backfill
   (Trigger → Backfill) or `scripts/load_history.py`.

3. **Run dbt**
   ```bash
   cd dbt
   export GCP_PROJECT=ba882-team9-fall26
   dbt debug --profiles-dir .
   dbt build --profiles-dir .      # run + test
   ```

## Loading history without Airflow

For a large date range, load each day once instead of running the DAG's backfill:

```bash
set -a; source .env; set +a
python scripts/load_history.py --start 2026-07-01 --end 2026-10-17
```

It writes the same GCS paths and raw partitions as the DAG, so the DAG can take over afterwards.

## ML anomaly detection (`dbt/models/ml`)

Two BigQuery ML models, trained and scored by dbt (pre-hooks in `dbt/macros/ml_models.sql`):

| Model | Type | Flags |
|---|---|---|
| `freq_arima_model` | `ARIMA_PLUS`, one series per borough x complaint type | days with far more requests than expected (`ml_freq_anomalies`) |
| `closing_time_model` | `BOOSTED_TREE_REGRESSOR` on log(1 + resolution hours) | requests closing, or still open, far slower than predicted (≥ 2.5 typical model errors, ~12x) (`ml_closing_scores`) |

Full plain-language guide: [docs/ml-anomaly-detection.md](docs/ml-anomaly-detection.md).

`ml_warnings` combines both for the dashboard's Warning section and shows whether the simple rule (`fct_daily_alerts` / type p90) flags the same thing. Thresholds are `ml_*` vars in `dbt_project.yml`.

```bash
cd dbt
dbt build -s +ml_warnings ml_closing_evaluation ml_closing_feature_importance
```

## GenAI weekly summary (`dags/nyc311_genai_summary.py`)

Phase 3: a GenAI pipeline that adds to the warehouse. Every Monday at 12:00 (New York),
after ingest and dbt have run, the DAG:

1. `collect_metrics` – SQL over `nyc311_marts` and `nyc311_ml.ml_warnings`: this week vs. last
   week by borough, complaint type and agency, the biggest spikes, overdue requests, chronic hotspots.
2. `generate_summary` – sends only those numbers to Gemini (`google-genai`, Vertex AI) with a
   Pydantic response schema, so the answer is always `headline`, `overview`, `key_findings`, `watch_list`.
3. `write_summary` – replaces that week's row in `nyc311_genai.weekly_summary`, along with the exact
   input (`metrics_json`), model and prompt version, so every summary can be traced back to its data.

The dashboard shows the latest row at the top of the Early warnings page.
Rebuild an older week: **Trigger DAG w/ config** → `{"week_end": "2026-11-29"}`.

One-time GCP setup: enable the **Vertex AI API** (Agent Platform) in the project and give the
pipeline's service account the **Vertex AI User** role (`roles/aiplatform.user`).
Code: `include/nyc311/genai_summary.py`.

## Deploying to Astro

Set these Environment Variables on the Astro Deployment (mark secrets as **Secret**):

| Variable | Secret | Value |
|---|---|---|
| `GCP_PROJECT` | | `ba882-team9-fall26` |
| `GCS_BUCKET` | | `team9-ba882-fall26-nyc311` |
| `BQ_RAW_DATASET` | | `nyc311_raw` |
| `BQ_LOCATION` | | `us-central1` |
| `NYC311_APP_TOKEN` | ✔ | NYC Open Data app token |
| `NYC311_LOOKBACK_DAYS` | | `4` (optional; days each run re-extracts) |
| `GCP_SA_KEY_JSON` | ✔ | full JSON content of the service-account key |
| `GENAI_MODEL` | | `gemini-3.8-flash` (optional; model for the weekly summary) |

## Working agreements

- Branch from `main`, open a PR, get one review, then merge.
- Track work in GitHub Issues.
- Raw tables are append-only and owned by Airflow. All business logic lives in dbt.
- Never commit `.env`, key files, or tokens.
