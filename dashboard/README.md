# NYC 311 Monitoring dashboard (Streamlit)

Reads the BigQuery tables built by dbt. Pages:

| Page | File | Reads |
| --- | --- | --- |
| Early warnings | `pages/warnings.py` | `ml_warnings`, `ml_freq_anomalies`, `ml_closing_scores`, `ml_closing_evaluation`, `ml_closing_feature_importance` |

The page has four tabs:

- **Overview**: headline counts with daily sparklines, a map of where requests run late (or spikes per borough), and the complaint types with the most warnings.
- **Complaint spikes**: a borough × complaint type heatmap (click a square) and that series' daily history with the model's normal range; a sensitivity slider shows how the model's strictness changes what it flags.
- **Slow requests**: predicted vs. actual closing time for a sample of requests, with a slider that moves the warning line and shows the exact number of warnings at each setting.
- **How it works**: the pipeline, the three steps, model accuracy, what drives closing time, and the model vs. the simple rules.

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

## Add a page

1. Create `pages/<name>.py` (a normal Streamlit script; `from lib import data` for BigQuery helpers).
2. Add it to the `pages` list in `app.py`.

Chart colours live in `lib/charts.py`: one fixed colour per warning type, so filtering never repaints the others.
