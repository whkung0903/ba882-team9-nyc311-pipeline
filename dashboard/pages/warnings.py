"""Warning section: what the ML models flagged (ml_warnings and friends)."""
from datetime import timedelta

import pandas as pd
import streamlit as st

from lib import charts, data
from lib.charts import WARNING_LABELS, WARNING_TYPES

st.title("Warnings")

try:
    warnings = data.load_warnings()
except Exception as err:  # most often: wrong dataset name or not logged in
    st.error(
        f"Could not read `{data.PROJECT}.{data.ML_DATASET}.ml_warnings`. "
        "Check ML_DATASET / GCP_PROJECT and your gcloud login."
    )
    st.exception(err)
    st.stop()

if warnings.empty:
    st.info("No warnings in the current window.")
    st.stop()

cutoff = warnings["reporting_cutoff_date"].max()
first_day = warnings["warning_date"].min()
st.caption(
    f"Data through **{cutoff:%a %b %d, %Y}** (latest complete day). "
    "Complaint spikes come from an ARIMA_PLUS time-series model; slow and late requests "
    "from a boosted-tree model of closing time. "
    f"Source: `{data.ML_DATASET}`."
)

# ---- filters, one row ---------------------------------------------------------
f1, f2, f3, f4 = st.columns([1.3, 1.4, 1.4, 1])
with f1:
    window = st.date_input(
        "Dates",
        value=(max(first_day, cutoff - timedelta(days=6)), cutoff),
        min_value=first_day,
        max_value=cutoff,
    )
with f2:
    types = st.multiselect(
        "Warning type", WARNING_TYPES, default=WARNING_TYPES, format_func=WARNING_LABELS.get
    )
with f3:
    boroughs = st.multiselect("Borough", sorted(warnings["borough"].dropna().unique()))
with f4:
    severities = st.multiselect("Severity", ["HIGH", "MEDIUM"], default=["HIGH", "MEDIUM"])

start, end = (window if isinstance(window, tuple) and len(window) == 2 else (window, window))
view = warnings[
    warnings["warning_date"].between(start, end)
    & warnings["warning_type"].isin(types)
    & warnings["severity"].isin(severities)
]
if boroughs:
    view = view[view["borough"].isin(boroughs)]

# ---- headline numbers ---------------------------------------------------------
def count(t: str) -> int:
    return int((view["warning_type"] == t).sum())

k1, k2, k3, k4 = st.columns(4)
k1.metric("Complaint spikes", f"{count('COMPLAINT_SPIKE'):,}")
k2.metric("Slow closes", f"{count('SLOW_CLOSE'):,}")
k3.metric("Running late (still open)", f"{count('RUNNING_LATE'):,}")
k4.metric("High severity", f"{int((view['severity'] == 'HIGH').sum()):,}")

if view.empty:
    st.info("No warnings match these filters.")
    st.stop()

# ---- overview -----------------------------------------------------------------
left, right = st.columns([1, 1.2])
with left:
    st.subheader("Warnings per day")
    st.altair_chart(charts.warnings_per_day(view), width="stretch")
with right:
    st.subheader("Complaint types with the most warnings")
    st.altair_chart(charts.top_complaint_types(view), width="stretch")

# ---- complaint spikes ---------------------------------------------------------
spikes = view[view["warning_type"] == "COMPLAINT_SPIKE"].sort_values(
    ["warning_date", "ratio"], ascending=[False, False]
)
st.header("Complaint spikes", divider="gray")
st.caption(
    "Days when a borough got far more of one complaint type than the model expected. "
    "'3x rule' shows whether the simple rule (3x the usual weekday) caught it too."
)
if spikes.empty:
    st.write("No complaint spikes for these filters.")
else:
    st.dataframe(
        spikes[["warning_date", "severity", "borough", "complaint_type", "actual_value",
                "expected_value", "ratio", "also_flagged_by_rule", "incident_address"]],
        hide_index=True,
        width="stretch",
        column_config={
            "warning_date": st.column_config.DateColumn("Date", format="ddd MMM D"),
            "severity": "Severity",
            "borough": "Borough",
            "complaint_type": "Complaint type",
            "actual_value": st.column_config.NumberColumn("Requests", format="%d"),
            "expected_value": st.column_config.NumberColumn("Expected", format="%.0f"),
            "ratio": st.column_config.NumberColumn("x expected", format="%.1fx"),
            "also_flagged_by_rule": st.column_config.CheckboxColumn("3x rule"),
            "incident_address": "Busiest address",
        },
    )
    series_keys = spikes[["borough", "complaint_type"]].drop_duplicates()
    options = [f"{b} | {t}" for b, t in series_keys.itertuples(index=False)]
    pick = st.selectbox("Show the history of", options)
    borough, complaint_type = pick.split(" | ", 1)
    series = data.load_series(borough, complaint_type)
    st.altair_chart(
        charts.spike_series(series, f"{complaint_type} in {borough.title()}: requests per day"),
        width="stretch",
    )
    st.caption("Blue line: requests per day. Shaded band: the model's normal range.")

# ---- slow and late requests ---------------------------------------------------
slow = view[view["warning_type"].isin(["SLOW_CLOSE", "RUNNING_LATE"])].sort_values(
    "ratio", ascending=False
)
st.header("Slow and late requests", divider="gray")
st.caption(
    "Requests that took, or are taking, far longer than the model predicts for similar "
    "requests (same type, agency, borough, time of day). "
    "'Over p90' shows whether they are also slower than 90% of past requests of that type."
)
if slow.empty:
    st.write("No slow or late requests for these filters.")
else:
    table = slow.assign(status=slow["warning_type"].map({"SLOW_CLOSE": "Closed", "RUNNING_LATE": "Still open"}))
    st.dataframe(
        table[["warning_date", "severity", "status", "complaint_type", "agency", "borough",
               "actual_value", "expected_value", "ratio", "also_flagged_by_rule",
               "incident_address", "request_id"]].head(1000),
        hide_index=True,
        width="stretch",
        column_config={
            "warning_date": st.column_config.DateColumn("Created", format="ddd MMM D"),
            "severity": "Severity",
            "status": "Status",
            "complaint_type": "Complaint type",
            "agency": "Agency",
            "borough": "Borough",
            "actual_value": st.column_config.NumberColumn("Hours so far / to close", format="%.0f"),
            "expected_value": st.column_config.NumberColumn("Expected hours", format="%.0f"),
            "ratio": st.column_config.NumberColumn("x expected", format="%.0fx"),
            "also_flagged_by_rule": st.column_config.CheckboxColumn("Over p90"),
            "incident_address": "Address",
            "request_id": "Request",
        },
    )
    if len(table) > 1000:
        st.caption(f"Showing the 1,000 slowest of {len(table):,}. Download for all of them.")
    st.download_button(
        "Download as CSV",
        table.to_csv(index=False).encode(),
        file_name=f"slow_requests_{start}_{end}.csv",
        mime="text/csv",
    )

# ---- models vs simple rules ---------------------------------------------------
st.header("How the models compare with simple rules", divider="gray")
try:
    agreement = data.load_agreement(days=(end - start).days + 1)
    agreement = agreement.rename(columns={
        "check_name": "Check", "both_flag": "Both flag it",
        "model_only": "Only the model", "rule_only": "Only the rule",
    })
    st.dataframe(agreement, hide_index=True, width="stretch")
    st.caption(
        "Rules: 3x the median of the same weekday (spikes) and slower than the type's p90 "
        "(slow requests). Counts ignore the borough and severity filters. "
        "Spike counts cover the selected number of days; slow-request counts cover the last 30 days."
    )
    with st.expander("Closing-time model accuracy and drivers"):
        evaluation, importance = data.load_model_quality()
        if not evaluation.empty:
            e = evaluation.iloc[0]
            m1, m2, m3 = st.columns(3)
            m1.metric("R² (share of variation explained)", f"{e['r2_score']:.2f}")
            m2.metric("Typical error", f"about {pow(2.718281828, e['mean_absolute_error']):.1f}x")
            m3.metric("Median error", f"about {pow(2.718281828, e['median_absolute_error']):.1f}x")
        st.dataframe(
            importance, hide_index=True, width="stretch",
            column_config={"feature": "Input", "attribution": st.column_config.ProgressColumn(
                "Importance", format="%.3f", min_value=0,
                max_value=float(importance["attribution"].max()) if not importance.empty else 1.0)},
        )
except Exception as err:
    st.warning("Model comparison tables are not available yet.")
    st.caption(str(err))
