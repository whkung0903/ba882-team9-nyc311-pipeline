# NYC311 ML Step: Anomaly Detection Explained

Nov 30, 2026 · Parthvi (with Grace) · Live version: [shared doc](https://claude.ai/artifact/8oq2wvQv2Rx9dSMLrkACmo)

## Summary

The ML step finds two kinds of unusual activity in NYC 311 data and writes them to one table, `ml_warnings`, that feeds the dashboard's Warning section. It is built and tested on branch `parthvi/ml`, waiting to be merged into `main`.

- **Complaint spikes:** a day when one borough gets far more of one complaint type than normal (for example, a sudden jump in Noise complaints in Brooklyn). Found by an **ARIMA_PLUS** time-series model.
- **Slow requests:** a request that closes, or is still open, far later than similar requests usually take. Found by a **boosted tree** model that predicts how long each request should take.

Everything runs inside BigQuery (BigQuery ML) and is built by dbt, just like the rest of our pipeline. No extra tools, servers or accounts are needed.

We also check both models on data they never saw, and compare them with simpler models and the alternatives we tested (see [How accurate are they?](#how-accurate-are-they) and [Why these models](#why-these-models-and-not-others)). The results are shown in the Streamlit dashboard (branch `parthvi/dashboard`, see [Dashboard](#dashboard)).

**Headline results (last 30 days):** 200 complaint spikes flagged (27 HIGH). The closing-time model explains 79% of the variation in closing time (R² 0.79) and is typically off by about 2x.

```mermaid
flowchart TD
    subgraph spikes [Complaint spikes]
        A1[int_daily_type_borough<br/>daily counts per borough and type] --> A2[ml_freq_training<br/>busy series only]
        A2 --> A3([freq_arima_model<br/>ARIMA_PLUS])
        A3 --> A4[ml_freq_anomalies<br/>expected range, spike flag, 3x rule flag]
    end
    subgraph slow [Slow requests]
        B1[int_requests_enriched<br/>+ int_type_benchmarks] --> B2[ml_closing_training<br/>clean closed requests, 25% sample]
        B2 --> B3([closing_time_model<br/>boosted tree])
        B3 --> B4[ml_closing_scores<br/>predicted vs actual, residual_z]
    end
    A4 --> W[ml_warnings<br/>COMPLAINT_SPIKE, SLOW_CLOSE, RUNNING_LATE]
    B4 --> W
    W --> D[Streamlit dashboard<br/>Warning section]
```

Rounded boxes are trained BigQuery ML models; the rest are dbt tables.

## Where everything lives

All ML code is in the dbt project, and all ML tables land in one BigQuery dataset: `nyc311_ml` for the team, `dev_<name>_ml` while developing (e.g. `dev_parthvi_ml`).

| File (in `dbt/`) | What it is |
| --- | --- |
| `models/ml/ml_freq_training.sql` | Training data for the spike model |
| `models/ml/ml_freq_anomalies.sql` | Trains the spike model, scores every day |
| `models/ml/ml_closing_training.sql` | Training data for the closing-time model |
| `models/ml/ml_closing_scores.sql` | Trains the closing-time model, scores recent requests |
| `models/ml/ml_closing_evaluation.sql` | Accuracy of the closing-time model |
| `models/ml/ml_closing_feature_importance.sql` | Which inputs matter most |
| `models/ml/ml_freq_backtest.sql` | Accuracy check of the spike model on 14 hidden days |
| `models/ml/ml_model_comparison.sql` | Chosen models vs. the alternatives we tested (built on request) |
| `models/ml/ml_warnings.sql` | Final warning list for the dashboard |
| `models/ml/ml.yml` | Column descriptions and data tests |
| `macros/ml_models.sql` | The `CREATE MODEL` statements and the shared feature list |
| `dbt_project.yml` | The `ml_*` settings (thresholds) |
| `tests/assert_ml_freq_anomalies_unique.sql` | Checks one row per series per day |

The two trained models are also saved in the same dataset: `freq_arima_model` and `closing_time_model`. Each is retrained every time its dbt model runs. The accuracy checks add `freq_arima_backtest`, and the comparison adds `closing_linear_model` and `closing_forest_model`.

## Model 1: complaint spikes (ARIMA_PLUS)

The spike model learns each borough's normal daily rhythm for each complaint type, then flags days that fall far outside it.

**The idea in plain words.** For every borough × complaint type pair (e.g. "BROOKLYN | Noise - Residential") we have a daily count. ARIMA_PLUS is a forecasting model: it learns the usual level, the trend, the weekly pattern (Mondays vs. Sundays) and US holidays. For each day it gives an expected range. A day far above that range is a **spike**.

**Why not just use the 3x rule?** The team already has `fct_daily_alerts`, which flags a day when the count is 3x the median of the same weekday over the last 3 weeks. That rule is simple and useful, but it ignores trends, holidays and how noisy each series is. The model handles those, and we keep both so we can compare them.

**What goes in** (`ml_freq_training`)

- Daily counts from `int_daily_type_borough`, from 2026-07-01 up to the latest complete day.
- Only busy series: on average at least 3 requests a day. For quiet series a jump from 0 to 2 is noise, not news.
- Borough "UNSPECIFIED" is left out, since there is no area to act on.

**Model settings** (in `macros/ml_models.sql`)

| Setting | Value | Meaning |
| --- | --- | --- |
| `model_type` | ARIMA_PLUS | Time-series forecasting model in BigQuery ML |
| `time_series_id_col` | series_id | One separate series per borough × type |
| `data_frequency` | DAILY | One point per day |
| `holiday_region` | US | Holidays are expected, not flagged |
| `auto_arima` | true | BigQuery picks the best model shape per series |
| `clean_spikes_and_dips` | true | Past spikes don't distort what "normal" is |

**What comes out** (`ml_freq_anomalies`, one row per series per day)

- `complaint_count` vs. `expected_count`, with `lower_bound` and `upper_bound` of the normal range.
- `anomaly_probability` (0 to 1) and `direction`: SPIKE, DROP or NORMAL.
- `is_ml_alert`: a SPIKE with probability above 0.99 and at least 5 requests.
- `agreement`: BOTH, ML_ONLY, RULE_ONLY or NEITHER, comparing the model with the 3x rule.

## Model 2: slow requests (boosted tree)

The closing-time model predicts how many hours each request should take to close, then flags requests that are far slower than that prediction.

**The idea in plain words.** A noise complaint usually closes within hours; a street light repair can take weeks. So "slow" only makes sense compared with similar requests. The model looks at what is known when a request is created (type, agency, borough, time of day…) and predicts its closing time. If the real time is far above the prediction, the request is unusual.

**What goes in** (`ml_closing_training`)

- Requests that closed cleanly: closed, not a duplicate, no data-quality flag, positive duration.
- Only requests created at least 30 days before the latest day, so slow ones have had time to close (same rule as `int_type_benchmarks`).
- Complaint types that almost never close are left out.
- A fixed 25% sample, about 300k rows. That is plenty of data, and it keeps training inside the time limit.

**Inputs the model uses** (the same list for training and scoring, in `closing_features()`): complaint type, complaint category, agency, borough, channel (phone, app…), location type, address type, day type (weekday/weekend/holiday), is holiday, hour created, day of week.

**Why a log scale?** Closing times range from minutes to months. The model predicts log(1 + hours) instead of hours, so a request that takes 10x longer counts the same whether it is 1 hour vs. 10 or 10 days vs. 100.

**Model settings**

| Setting | Value | Meaning |
| --- | --- | --- |
| `model_type` | BOOSTED_TREE_REGRESSOR | Many small decision trees, each fixing the last one's errors |
| `max_iterations` | 30 | Up to 30 trees (stops early if no longer improving) |
| `max_tree_depth` | 6 | How detailed each tree can get |
| `learn_rate` | 0.1 | How big a step each tree takes |
| `subsample` | 0.8 | Each tree sees 80% of rows, which reduces overfitting |
| `data_split_eval_fraction` | 0.2 | 20% of rows held back to test accuracy |

**When is a request "too slow"?** We measure how far the real time is from the prediction, in units of the model's typical error (on the log scale). This is the `residual_z` column.

- `residual_z` ≥ 2.5 and at least 24 hours late → warning (MEDIUM). Since the model is typically off by about 2x, 2.5 errors is roughly 12x slower than predicted.
- `residual_z` ≥ 3.5 → HIGH.
- The 24-hour minimum stops a 10-minute job taking 40 minutes from counting.

**What comes out** (`ml_closing_scores`, one row per request created in the last 30 days)

- `observed_hours`: real closing time, or for open requests the age so far.
- `predicted_hours`, `slowness_ratio` (observed ÷ predicted), `extra_hours`, `residual_z`.
- `is_ml_alert` and `severity`.
- `rule_over_p90_flag`: the simple rule for comparison, slower than 90% of past requests of that type.
- `type_p50_hours`: the typical (median) time for the type, used as the simple guess in accuracy checks.
- `latitude`, `longitude`: where the request is, for the dashboard map.

## The warnings table (what the dashboard reads)

`ml_warnings` is the one table the dashboard needs: one row per warning, both models combined, already sorted into three types. Complaint spikes cover every day since July 1; slow and late requests cover requests created in the last 30 days, because older requests are the ones the closing-time model learned from.

| Warning type | Comes from | Meaning |
| --- | --- | --- |
| COMPLAINT_SPIKE | Spike model | A borough had far more of one complaint type than expected that day |
| SLOW_CLOSE | Closing-time model | A closed request took far longer than predicted |
| RUNNING_LATE | Closing-time model | An open request is already far past its predicted time |

| Column | What it holds |
| --- | --- |
| `warning_date` | Day of the spike, or the day the request was created |
| `warning_type`, `severity` | Type above; HIGH or MEDIUM |
| `borough`, `complaint_type`, `agency` | Where and what |
| `request_id`, `incident_address` | The request (slow warnings), or the busiest address that day (spikes) |
| `actual_value`, `expected_value`, `unit` | e.g. 48 vs. 12 requests per day, or 300 vs. 20 hours to close |
| `ratio` | actual ÷ expected |
| `also_flagged_by_rule` | Whether the simple rule (3x weekday median, or over type p90) catches it too |
| `message` | A ready-made one-line sentence for the dashboard |
| `reporting_cutoff_date` | The latest complete day the warnings cover |

**ML vs. simple rules.** Both scored tables keep the old rule's flag next to the model's. This lets the dashboard and the presentation show where the model agrees with the rule, and what it catches that the rule misses (and the other way round).

## How accurate are they?

Both models are checked on data they never saw, against a simple guess. If a model can't beat the simple guess, it isn't worth using.

| Model | How we test it | Compared with | Measure |
| --- | --- | --- | --- |
| Spike model (ARIMA_PLUS) | A copy is trained **without the last 14 days**, then forecasts them (`ml_freq_backtest`) | "Same weekday last week" | **Typical miss %**: average gap from the real daily count (lower is better); also the share of days inside its 95% range (should be ~95%) |
| Closing-time model (boosted tree) | Scored on **requests from the last 30 days**, created after its training window | "Typical time for that complaint type" | **Within 2x**: share of requests predicted within 2x of the real time (higher is better); R² on its 20% held-out split |

**Results (Nov 30 build):** the spike model's typical daily miss was 31.5% vs. 38% for "same weekday last week". The closing-time model predicted 64.3% of recent requests within 2x, vs. 65.4% for simply guessing the type's typical time. So on everyday accuracy both models are about as good as a strong simple guess, not clearly better. See the comparison below for what that means.

## Why these models (and not others)

We picked each model for the shape of its problem, then tested the main alternatives on the same data (`ml_model_comparison`; the dashboard's "How it works" tab draws it).

**Complaint spikes are a time-series problem.** Each borough × complaint type is a daily count with a trend, a weekly rhythm and holidays. ARIMA_PLUS models exactly those parts, handles hundreds of series at once, and gives an expected *range*, which is what turns "unusual" into a rule.

**Closing time is a table-prediction problem.** It depends on combinations of categories (the same complaint is fast for one agency, slow for another). Boosted trees learn such combinations well, take text categories directly, and show which inputs matter.

| Alternative | Tested? | Why we didn't pick it |
| --- | --- | --- |
| Linear regression | Yes | Treats each input separately, so it misses combinations like "slow *for this agency*". |
| Random forest | Yes | Also many trees, but built independently; boosted trees learn from each other's mistakes, which usually helps on data like ours. |
| Same weekday last week / 4-week average | Yes | Easy, but no trend, holidays or range, so it can't tell a real spike from noise. |
| Neural network (DNN) | No | Needs more data and tuning, costs more in BigQuery, hard to explain. |
| Prophet / LSTM | No | Not available in BigQuery; would need a separate server. ARIMA_PLUS gives the same trend + weekly + holiday split in SQL. |
| Isolation forest / k-means | No | Flag strange rows but don't say what "normal" is, so a warning can't say "48 vs. 12 expected". |
| AutoML | No | Expensive and slow for a class budget, and a black box. |

**Comparison results (Nov 30 build, data the models never saw):**

| Task | Model | Score |
| --- | --- | --- |
| Closing time (within 2x, higher is better) | Typical time for the type (simple guess) | 65.4% |
| | **Boosted tree (chosen)** | **64.3%** |
| | Random forest | 63.1% |
| | Linear regression | 62.4% |
| Daily counts (typical miss, lower is better) | Average of last 4 weeks (simple guess) | 30.9% |
| | **ARIMA_PLUS (chosen)** | **31.5%** |
| | Same weekday last week | 38.0% |

**What this means:**

- Among the ML models, our picks came out on top: boosted tree beat random forest and linear regression, and ARIMA_PLUS beat "last week".
- But the strongest simple guesses tie the ML models on everyday accuracy (within about 1 point). Most of what predicts a 311 request is simply its complaint type and the recent level.
- We keep the models for what the simple guesses can't do: ARIMA_PLUS gives an expected range and handles holidays and trend, which is what makes a spike measurable; the boosted tree adjusts for agency, borough, channel and time, so a warning compares like with like.
- Fair test (Dec 1, `ml_closing_fair_test`): fresh models trained on Jul–Aug, tested on 294,576 requests created Sep 29–Oct 28 (only 8.8% still open). Same conclusion: the boosted tree is the best ML model, but complaint type alone predicts closing time about as well.

| Fair test (older month) | Within 2x | Typical miss |
| --- | --- | --- |
| Typical time for the type (simple guess) | 63.8% | 2.05x |
| **Boosted tree (chosen)** | **60.4%** | **2.07x** |
| Linear regression | 59.9% | 2.09x |
| Random forest | 58.5% | 2.14x |

## Results and what we tuned

Both models train and pass all their data tests. The spike model gives a manageable warning list as-is; the closing-time threshold had to be tightened once.

**Closing-time model accuracy** (on the 20% held-out requests, log scale, from `ml_closing_evaluation`)

| Metric | Value | In plain words |
| --- | --- | --- |
| R² | 0.79 | Explains about 79% of the differences in closing time |
| Mean absolute error | 0.76 | Typical prediction is off by about 2.1x |
| Median absolute error | 0.60 | Half of predictions are within about 1.8x |

**Spike model.** 200 spikes flagged in the last 30 days (27 HIGH, 173 MEDIUM), about 7 a day across the city.

**Tuning the slow-request threshold**

1. First version: warn when a request is 3x slower than predicted. Result: about 25,000 warnings in 30 days (8% of all requests). Far too many to act on.
2. Why: the model is typically off by about 2x, so 3x is barely past normal error.
3. Fix: measure lateness in units of the model's own error (`residual_z`) and warn at 2.5 errors (about 12x slower). This is a standard way to flag outliers from a model's residuals.
4. The threshold is a setting (`ml_slow_z`). Trying 2, 2.5 and 3 and comparing warning counts is our hyperparameter tuning.

Open question: warning counts after the 2.5 change still need to be recorded here.

**Finding worth presenting: seasonal drift.** HEAT/HOT WATER caused the most slow-request warnings. Our training data starts in July, so the model has never seen a heating season; winter heat complaints look extremely slow next to summer ones. This is a real limitation and the main reason to retrain regularly as new months arrive.

Other types with many warnings: Street Light Condition, Unsanitary Condition, Plumbing, Homeless Person Assistance and Noise - Residential.

## How to run it yourself

Anyone on the team can build the ML tables into their own dev datasets from Cloud Shell in about 10 minutes.

1. Point Cloud Shell at the team project and your own datasets:

   ```bash
   gcloud config set project ba882-team9-fall26
   export GCP_PROJECT=ba882-team9-fall26 GOOGLE_CLOUD_PROJECT=ba882-team9-fall26
   export DBT_DATASET=dev_<yourname>
   echo $GCP_PROJECT $DBT_DATASET
   ```

2. Get the branch:

   ```bash
   cd ~/ba882-team9-nyc311-pipeline
   git fetch
   git checkout -b parthvi/ml --track origin/parthvi/ml
   ```

3. Build everything the ML needs, plus the ML tables:

   ```bash
   cd dbt
   dbt build -s +ml_warnings ml_closing_evaluation ml_closing_feature_importance
   ```

4. Optional, once: build the model comparison (trains linear regression and random forest, a few minutes):

   ```bash
   dbt build -s ml_model_comparison --vars '{ml_compare_models: true}'
   ```

5. Look at the results:

   ```bash
   bq query --use_legacy_sql=false 'select warning_type, severity, count(*) n from `ba882-team9-fall26.dev_<yourname>_ml.ml_warnings` group by 1,2 order by 1,2'
   ```

**Settings you can change** (in `dbt_project.yml`, or for one run with `--vars '{ml_slow_z: 3}'`)

| Setting | Default | What it controls |
| --- | --- | --- |
| `ml_min_avg_daily` | 3 | Minimum average requests a day for a series to be modelled |
| `ml_anomaly_prob_threshold` | 0.99 | How unusual a day must be to count as an anomaly |
| `ml_min_spike_count` | 5 | Minimum requests for a spike warning |
| `ml_closing_sample_rate` | 0.25 | Share of closed requests used to train the closing-time model |
| `ml_slow_z` | 2.5 | How many typical errors slower than predicted before a warning |
| `ml_slow_min_extra_hours` | 24 | Minimum hours late before a warning |
| `ml_warning_days` | 30 | How many days back the slow / late request warnings go |
| `ml_spike_warning_days` | 0 | Spike warnings: 0 = every day since July 1, or only the last N days |
| `ml_backtest_days` | 14 | Days hidden from the spike model for its accuracy check |
| `ml_compare_models` | false | Set to true to build `ml_model_comparison` (trains 2 extra models) |

**Problems we hit, and the fix**

| Error | Cause | Fix |
| --- | --- | --- |
| `depends on a node named 'int_requests_enriched' which was not found` | An old local branch with the same name was checked out | Rename the old one (`git branch -m parthvi/ml parthvi/ml-old`), then check out the remote branch as in step 2 |
| `Job timed out after 5 min` on `ml_closing_scores` | Training on 1.2M rows was too slow for the 5-minute query limit | Train on a 25% sample; query limit raised to 15 min (`DBT_TIMEOUT_SECONDS`) |
| `Not found: Table ... fct_hotspots` (or `fct_overdue_requests`, `fct_agency_daily_flow`) | Tests for marts that weren't built in your dev datasets | Harmless for ML. A full `dbt build` clears them |
| dbt queries the wrong project | Cloud Shell started in your personal project | Step 1 above |

## Dashboard

The Streamlit app is in `dashboard/` on branch `parthvi/dashboard` (built on this branch). It reads the ML tables and has four tabs:

- **Overview:** headline counts, clickable warnings-by-day and by-borough charts, a map, top complaint types.
- **Complaint spikes:** clickable heatmap, the series with the model's normal range and a sensitivity slider, what ARIMA_PLUS learned (trend and weekly rhythm), and the 14-day backtest.
- **Slow requests:** predicted vs. actual scatter with a movable warning line, and a "Try it" predictor that asks the real model how long a request should take.
- **How it works:** pipeline, the two models (what, why, accuracy), the model comparison, what drives closing time.

Run it from Cloud Shell (Web Preview, port 8080):

```bash
pip install -r dashboard/requirements.txt
export GCP_PROJECT=ba882-team9-fall26 ML_DATASET=dev_<yourname>_ml
streamlit run dashboard/app.py --server.port 8080 --server.enableCORS false --server.enableXsrfProtection false
```

## Before merging into main

The branch is ready for review; three things change for the whole team once it is merged.

- **Daily retraining on Astro.** The `nyc311_dbt` DAG runs every dbt model, so after merging and a full `astro deploy` both models retrain every morning at 9:00. That keeps them fresh (helpful for the heating-season drift). To retrain less often, exclude `tag:ml` from the daily DAG and run it on its own schedule.
- **Longer query time limit.** `profiles.yml` now reads `DBT_TIMEOUT_SECONDS`, default 900 seconds (was 300), so model training fits. This applies to every model, but only matters for long queries.
- **Cost.** All queries bill to the `ba882-team9-fall26` project's billing account. Building each ML training table scanned about 1.5 GiB on the first run. Boosted-tree training costs more per GiB than normal queries, which is why it trains on a 25% sample.

**Next steps**

- [ ] Record the warning counts after the `ml_slow_z` = 2.5 change
- [ ] Open the pull request from `parthvi/ml` into `main` for Grace to review
- [ ] Build the Streamlit Warning page on `ml_warnings` (Parthvi and Grace)
- [ ] Add model choice, accuracy, tuning and the drift finding to the 12/8 slides

## Glossary

| Term | Meaning |
| --- | --- |
| Anomaly | A data point far from what is normal or expected |
| ARIMA_PLUS | BigQuery ML's time-series forecasting model; learns trend, weekly pattern and holidays |
| Boosted tree | A model made of many small decision trees, each correcting the previous ones |
| BigQuery ML (BQML) | Training and using ML models with SQL, inside BigQuery |
| Feature | An input the model uses to predict (e.g. agency, borough) |
| Held-out / eval split | Data kept aside during training, used to test accuracy fairly |
| Log scale | Working with log(1 + hours) so ratios (2x, 10x) matter, not raw hour gaps |
| R² | Share of the variation the model explains; 1.0 is perfect, 0 is no better than the average |
| Residual | Actual minus predicted |
| `residual_z` | Residual divided by the model's typical error; how many typical errors off a request is |
| p90 | The time within which 90% of past requests of a type closed |
| Seasonal drift | Patterns change with the season, so a model trained in summer misjudges winter |
| Pre-hook | SQL that dbt runs just before building a model; here it retrains the BQML model |
| Backtest | Hide recent data from a model, let it predict, then compare with what really happened |
| Baseline / simple guess | A no-ML prediction (e.g. "same as last week") a model must beat to be worth using |
| Typical miss % | Average gap between prediction and the real count, as a share of the real count |
