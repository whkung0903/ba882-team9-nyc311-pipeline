# NYC 311 Monitoring dashboard (Streamlit)

Reads the BigQuery tables built by dbt. Pages:

| Page | File | Reads |
| --- | --- | --- |
| Early warnings | `pages/warnings.py` | `ml_warnings`, `ml_freq_anomalies`, `ml_closing_scores`, `ml_closing_evaluation`, `ml_closing_feature_importance`, `nyc311_genai.weekly_summary` |

The page has four tabs:

- **Overview**: headline counts with daily sparklines, a map of where requests run late (or spikes per borough), and the complaint types with the most warnings.
- **Complaint spikes**: a borough × complaint type heatmap (click a square) and that series' daily history with the model's normal range; a sensitivity slider shows how the model's strictness changes what it flags.
- **Slow requests**: predicted vs. actual closing time for a sample of requests, with a slider that moves the warning line and shows the exact number of warnings at each setting.
- **How it works**: the pipeline, the three steps, model accuracy, what drives closing time, and the model vs. the simple rules.

At the top, a GenAI weekly briefing (latest row of `nyc311_genai.weekly_summary`, written by the `nyc311_genai_summary` DAG). The page still works if that table does not exist yet.

Charts come first; the raw rows are in "See the data" expanders.
The map needs `latitude`/`longitude` in `ml_warnings`: rebuild with `dbt build -s ml_closing_scores+` if it is empty.

How the ML tables are made: [docs/ml-anomaly-detection.md](../docs/ml-anomaly-detection.md).

## Run it in Cloud Shell

```bash
cd ~/ba882-team9-nyc311-pipeline
pip install -r dashboard/requirements.txt
export GCP_PROJECT=ba882-team9-fall26
export ML_DATASET=dev_parthvi_ml      # your dev tables; leave unset for the team's nyc311_ml
streamlit run dashboard/app.py --server.port 8080
```

Then **Web Preview → Preview on port 8080** (top right of Cloud Shell).
Uses your gcloud login; query results are cached for an hour.

If the page never loads and the terminal shows `Rejecting WebSocket connection with
disallowed Origin or Host header`, newer Streamlit is blocking Cloud Shell's preview
address. Allow your own preview origin (it differs per person):

```bash
python3 -m streamlit run dashboard/app.py --server.port 8080 \
  --server.corsAllowedOrigins "https://8080-cs-XXXX.cloudshell.dev"
```

## Deploy to Cloud Run

The team dashboard runs on Cloud Run, so anyone with the link can open it without
Cloud Shell. It reads the shared `nyc311_ml` tables, which `nyc311_dbt` refreshes
every morning, so new data shows up without a redeploy. Redeploy only when the
dashboard code changes.

**One-time setup:** a service account that can only read BigQuery.

```bash
gcloud iam service-accounts create nyc311-dashboard \
  --display-name "NYC 311 dashboard (Cloud Run)"
for role in roles/bigquery.dataViewer roles/bigquery.jobUser; do
  gcloud projects add-iam-policy-binding ba882-team9-fall26 \
    --member "serviceAccount:nyc311-dashboard@ba882-team9-fall26.iam.gserviceaccount.com" \
    --role "$role"
done
```

**Deploy** (from the repo root; builds `dashboard/Dockerfile` with Cloud Build):

```bash
gcloud run deploy nyc311-dashboard \
  --source dashboard \
  --region us-central1 \
  --service-account nyc311-dashboard@ba882-team9-fall26.iam.gserviceaccount.com \
  --allow-unauthenticated \
  --memory 1Gi \
  --max-instances 2
```

The first deploy may ask to enable Cloud Build / Artifact Registry and to create a
repository: answer `Y`. It prints the app's `https://nyc311-dashboard-….run.app` URL.

- `--allow-unauthenticated` makes the link public (NYC 311 is public data). Drop it to
  limit access to people granted `roles/run.invoker`.
- Cloud Run scales to zero when nobody is looking, and the one-hour query cache keeps
  BigQuery costs low; `--max-instances 2` caps both.
- The container needs no key file: Cloud Run gives it the service account's credentials.

## Add a page

1. Create `pages/<name>.py` (a normal Streamlit script; `from lib import data` for BigQuery helpers).
2. Add it to the `pages` list in `app.py`.

Chart colours live in `lib/charts.py`: one fixed colour per warning type, so filtering never repaints the others.
