"""NYC 311 Early Warning: what the ML models flagged, and how they work.

Four tabs: Overview (map + headline numbers), Complaint spikes, Slow requests,
How it works. Charts first; the raw rows sit in "See the data" expanders.
"""
from datetime import timedelta

import pandas as pd
import pydeck as pdk
import streamlit as st

from lib import charts, data
from lib.charts import MODEL, RULE, WARNING_LABELS, WARNING_RGB

DOC_URL = "https://github.com/whkung0903/ba882-team9-nyc311-pipeline/blob/main/docs/ml-anomaly-detection.md"
BOROUGH_CENTERS = {
    "MANHATTAN": (40.7831, -73.9712), "BROOKLYN": (40.6500, -73.9496), "QUEENS": (40.7282, -73.7949),
    "BRONX": (40.8448, -73.8648), "STATEN ISLAND": (40.5795, -74.1502),
}

st.markdown(
    """
    <style>
      .block-container {padding-top: 2rem;}
      [data-testid="stTabs"] button p {font-size: 1.05rem; font-weight: 600;}
      .legend-dot {display:inline-block; width:11px; height:11px; border-radius:50%; margin:0 6px 0 14px;}
      .step {border-radius: 12px; padding: 16px 18px; background: #f4f8fe; height: 100%;}
      .step b {font-size: 1.05rem;}
      .step .num {color:#257de0; font-weight:700; font-size:1.6rem; line-height:1;}
    </style>
    """,
    unsafe_allow_html=True,
)

def _fmt_hours(h: float) -> str:
    if h < 1:
        return f"{h * 60:.0f} min"
    if h < 48:
        return f"{h:.0f} hours"
    return f"{h / 24:.0f} days"


# ---- data ---------------------------------------------------------------------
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
    st.info("No warnings in the current window yet.")
    st.stop()

cutoff = warnings["reporting_cutoff_date"].max()
first_day = warnings["warning_date"].min()
slow_rows = warnings[warnings["warning_type"].isin(["SLOW_CLOSE", "RUNNING_LATE"])]
slow_first = slow_rows["warning_date"].min() if not slow_rows.empty else None
SLOW_NOTE = (f"Slow and late requests cover requests created since {slow_first:%b %d} "
             "(the last 30 days); older requests are the ones the model learned from." if slow_first else "")

# ---- header + filters (one row) ------------------------------------------------
head, f1, f2 = st.columns([2.2, 1.2, 1.2], vertical_alignment="bottom")
with head:
    st.title("NYC 311 Early Warning")
    st.caption(f"Machine learning on NYC 311 requests · **{first_day:%b %d} – {cutoff:%b %d, %Y}**")
with f1:
    window = st.date_input("Dates", value=(first_day, cutoff), min_value=first_day, max_value=cutoff,
                           help="Complaint spikes go back to the start of the data; slow and late requests "
                                "cover the last 30 days.")
with f2:
    boroughs = st.multiselect("Borough", sorted(warnings["borough"].dropna().unique()), placeholder="All boroughs")

# ---- GenAI weekly briefing (dags/nyc311_genai_summary.py) ------------------------
try:
    brief = data.load_weekly_summary()
except Exception:  # table not built yet, or no access: the page works without it
    brief = None
if brief is not None:
    with st.container(border=True):
        st.markdown(f":material/auto_awesome: **This week in 311:** {brief['headline']}")
        st.caption(f"{pd.Timestamp(brief['week_start']):%b %d} – {pd.Timestamp(brief['week_end']):%b %d, %Y} · "
                   f"written by {brief['model']} from the pipeline's weekly numbers")
        with st.expander("Read the weekly briefing"):
            st.write(brief["overview"])
            b1, b2 = st.columns(2)
            with b1:
                st.markdown("**Key findings**")
                st.markdown("\n".join(f"- {x}" for x in brief["key_findings"]))
            with b2:
                st.markdown("**Watch next week**")
                st.markdown("\n".join(f"- {x}" for x in brief["watch_list"]))

start, end = window if isinstance(window, tuple) and len(window) == 2 else (window, window)
days = (end - start).days + 1
in_borough = warnings["borough"].isin(boroughs) if boroughs else pd.Series(True, index=warnings.index)
view = warnings[warnings["warning_date"].between(start, end) & in_borough]
before = warnings[warnings["warning_date"].between(start - timedelta(days=days), start - timedelta(days=1)) & in_borough]
has_before = first_day <= start - timedelta(days=days)

overview, spikes_tab, slow_tab, how_tab = st.tabs(
    ["Overview", "Complaint spikes", "Slow requests", "How it works"]
)

# ================================================================================
with overview:
    def kpi(col, label, mask_now, mask_before, help_text):
        now = view[mask_now(view)]
        daily = now.groupby("warning_date").size().reindex(
            pd.date_range(start, end).date, fill_value=0).tolist()
        delta = (len(now) - int(mask_before(before).sum())) if has_before else None
        col.metric(label, f"{len(now):,}", delta=f"{delta:+,} vs previous {days} days" if delta is not None else None,
                   delta_color="inverse", border=True, chart_data=daily, chart_type="bar", help=help_text)

    k1, k2, k3, k4 = st.columns(4)
    kpi(k1, "Complaint spikes", lambda d: d["warning_type"] == "COMPLAINT_SPIKE",
        lambda d: d["warning_type"] == "COMPLAINT_SPIKE",
        "Days a borough got far more of one complaint type than the model expected.")
    kpi(k2, "Slow closes", lambda d: d["warning_type"] == "SLOW_CLOSE",
        lambda d: d["warning_type"] == "SLOW_CLOSE",
        "Closed requests that took far longer than similar requests usually take. Covers the last 30 days.")
    kpi(k3, "Running late", lambda d: d["warning_type"] == "RUNNING_LATE",
        lambda d: d["warning_type"] == "RUNNING_LATE",
        "Requests still open and already far past their predicted closing time. Covers the last 30 days.")
    kpi(k4, "High severity", lambda d: d["severity"] == "HIGH", lambda d: d["severity"] == "HIGH",
        "The most extreme warnings of any type.")

    if SLOW_NOTE and slow_first and start < slow_first:
        st.caption(":material/info: " + SLOW_NOTE)
    if view.empty:
        st.info("No warnings for these dates and boroughs.")
    else:
        st.caption("Click a bar to filter the map and the chart below it. Double-click to reset.")
        c_day, c_boro = st.columns([3, 2], gap="large")
        with c_day:
            st.subheader("When?")
            day_event = st.altair_chart(charts.daily_bars(view, slow_first), on_select="rerun", key="ov_day", width="stretch")
        with c_boro:
            st.subheader("Which borough?")
            boro_event = st.altair_chart(charts.borough_bars(view), on_select="rerun", key="ov_boro", width="stretch")
        ov = view
        picked_days = [p["day"] for p in (day_event.selection.get("day") or [])] if day_event else []
        picked_boros = [p["borough"] for p in (boro_event.selection.get("boro") or [])] if boro_event else []
        if picked_days:
            ov = ov[pd.to_datetime(ov["warning_date"]).dt.strftime("%Y-%m-%d").isin(picked_days)]
        if picked_boros:
            ov = ov[ov["borough"].isin(picked_boros)]
        if picked_days or picked_boros:
            st.info("Filtered to " + ", ".join(
                [pd.Timestamp(d).strftime("%b %d") for d in picked_days] + [b.title() for b in picked_boros]),
                icon=":material/filter_alt:")

        left, right = st.columns([3, 2], gap="large")
        with left:
            st.subheader("Where are the warnings?")
            layer_choice = st.segmented_control(
                "Show", ["Slow & late requests", "Complaint spikes by borough"],
                default="Slow & late requests", label_visibility="collapsed")
            layers, tooltip = [], None
            if layer_choice == "Complaint spikes by borough":
                per_b = ov[ov["warning_type"] == "COMPLAINT_SPIKE"].groupby("borough").size().rename("spikes").reset_index()
                per_b = per_b[per_b["borough"].isin(BOROUGH_CENTERS)]
                per_b["lat"] = per_b["borough"].map(lambda b: BOROUGH_CENTERS[b][0])
                per_b["lon"] = per_b["borough"].map(lambda b: BOROUGH_CENTERS[b][1])
                per_b["name"] = per_b["borough"].str.title()
                per_b["label"] = per_b["spikes"].astype(str)
                layers = [
                    pdk.Layer("ScatterplotLayer", per_b, get_position="[lon, lat]", get_radius="spikes",
                              radius_scale=180, radius_min_pixels=14, radius_max_pixels=70,
                              get_fill_color=[37, 125, 224, 170], get_line_color=[255, 255, 255],
                              line_width_min_pixels=2, stroked=True, pickable=True),
                    pdk.Layer("TextLayer", per_b, get_position="[lon, lat]", get_text="label",
                              get_size=16, get_color=[255, 255, 255], font_weight=700),
                ]
                tooltip = {"html": "<b>{name}</b><br/>{spikes} complaint spikes"}
            else:
                pts = ov[ov["warning_type"].isin(["SLOW_CLOSE", "RUNNING_LATE"])].dropna(subset=["latitude", "longitude"]).copy()
                if pts.empty:
                    st.info("No mapped requests here. (If this stays empty, rebuild the ML tables: "
                            "`dbt build -s ml_closing_scores+` adds the coordinates.)")
                pts["rgb"] = pts["warning_type"].map(WARNING_RGB)
                pts["kind"] = pts["warning_type"].map(WARNING_LABELS)
                pts["hours"] = pts["actual_value"].round(0).astype("Int64").astype(str)
                pts["expected"] = pts["expected_value"].round(0).astype("Int64").astype(str)
                layers = [pdk.Layer("ScatterplotLayer", pts, get_position="[longitude, latitude]",
                                    get_fill_color="rgb", opacity=0.75, get_radius=60,
                                    radius_min_pixels=3, radius_max_pixels=9, pickable=True)]
                tooltip = {"html": "<b>{complaint_type}</b><br/>{kind} · {agency}<br/>"
                                   "{hours} h (expected about {expected} h)"}
                st.markdown(
                    "".join(f"<span class='legend-dot' style='background:rgb({','.join(map(str, WARNING_RGB[t]))})'></span>"
                            f"{WARNING_LABELS[t]}" for t in ["SLOW_CLOSE", "RUNNING_LATE"]),
                    unsafe_allow_html=True)
            st.pydeck_chart(pdk.Deck(layers=layers, map_style="light", tooltip=tooltip,
                                     initial_view_state=pdk.ViewState(latitude=40.705, longitude=-73.93, zoom=9.4)),
                            height=430)
        with right:
            st.subheader("Which complaints?")
            st.altair_chart(charts.top_complaint_types(ov), width="stretch")

# ================================================================================
with spikes_tab:
    sp = view[view["warning_type"] == "COMPLAINT_SPIKE"]
    st.markdown("**A spike** = a day when a borough gets far more of one complaint type than the model "
                "expected. Click a square to see its history.")
    if sp.empty:
        st.info("No complaint spikes for these dates and boroughs.")
    else:
        left, right = st.columns([1, 1.45], gap="large")
        with left:
            event = st.altair_chart(charts.spike_heatmap(sp), on_select="rerun", key="spike_heat",
                                    width="stretch")
            picked = (event.selection.get("cell") or []) if event else []
        if picked:
            borough, ctype = picked[0]["borough"], picked[0]["complaint_type"]
        else:
            top = sp.groupby(["borough", "complaint_type"]).size().idxmax()
            borough, ctype = top
        with right:
            series = data.load_series(borough, ctype)
            sensitivity = st.select_slider(
                "Model sensitivity: how unusual must a day be?",
                options=[0.9, 0.95, 0.99, 0.995, 0.999], value=0.99,
                format_func=lambda p: {0.9: "Loose", 0.95: "", 0.99: "Our setting", 0.995: "", 0.999: "Strict"}[p] or f"{p}",
                help="The model gives every day a probability of being unusual. "
                     "Lower the bar and it flags more days; raise it and only the extreme days remain.")
            series["model_flag"] = (series["anomaly_probability"] >= sensitivity) & \
                                   (series["complaint_count"] > series["expected_count"]) & \
                                   (series["complaint_count"] >= 5)
            st.altair_chart(charts.spike_series(series, f"{ctype} · {borough.title()}"), width="stretch")
            n_model, n_rule = int(series["model_flag"].sum()), int(series["rule_alert_flag"].sum())
            st.markdown(
                f"<span class='legend-dot' style='background:#b6d5f8;margin-left:0'></span>shaded band = what the model "
                f"expects &nbsp;·&nbsp; the model flags <b style='color:{MODEL}'>{n_model}</b> days, "
                f"the 3x rule flags <b style='color:{RULE}'>{n_rule}</b>",
                unsafe_allow_html=True)
        st.divider()
        st.subheader(f"What the model learned about {ctype} in {borough.title()}")
        st.caption("ARIMA_PLUS splits the daily counts into a slow trend and a weekly rhythm "
                   "(holidays too). Normal = trend + weekly rhythm. Spikes are days far above that.")
        try:
            decomp = data.load_decomposition(borough, ctype)
            d1, d2 = st.columns([1.6, 1], gap="large")
            d1.altair_chart(charts.trend_chart(decomp), width="stretch")
            d2.altair_chart(charts.weekly_pattern(decomp), width="stretch")
        except Exception as err:
            st.caption(f"Pattern not available: {err}")

        st.subheader("Could the model have seen it coming?")
        try:
            bt = data.load_backtest_series(borough, ctype)
        except Exception:
            bt = pd.DataFrame()
        if bt.empty:
            st.caption("Backtest not built yet (dbt build -s ml_freq_backtest).")
        else:
            st.caption(f"We hid the last {len(bt)} days from a copy of the model and asked it to forecast them. "
                       "Orange band = its 95% range.")
            st.altair_chart(charts.backtest_chart(series, bt, ""), width="stretch")
            miss_m = (bt["actual_count"] - bt["forecast_count"]).abs().sum() / max(bt["actual_count"].sum(), 1)
            miss_n = (bt["actual_count"] - bt["naive_count"]).abs().sum() / max(bt["actual_count"].sum(), 1)
            inside = bt["inside_range"].mean()
            b1, b2, b3 = st.columns(3)
            b1.metric("Model's typical miss", f"{miss_m:.0%}", border=True,
                      help="Average gap between forecast and actual, as a share of the actual count.")
            b2.metric("Simple guess's typical miss", f"{miss_n:.0%}", border=True,
                      help="Guess = same weekday in the last week the model saw.")
            b3.metric("Days inside the model's range", f"{inside:.0%}", border=True,
                      help="With a 95% range, about 95% of normal days should land inside.")

        with st.expander("See the data"):
            st.dataframe(
                sp.sort_values(["warning_date", "ratio"], ascending=[False, False])[
                    ["warning_date", "borough", "complaint_type", "actual_value", "expected_value", "ratio",
                     "severity", "also_flagged_by_rule", "incident_address"]],
                hide_index=True, width="stretch",
                column_config={
                    "warning_date": st.column_config.DateColumn("Date", format="ddd MMM D"),
                    "borough": "Borough", "complaint_type": "Complaint type",
                    "actual_value": st.column_config.NumberColumn("Requests", format="%d"),
                    "expected_value": st.column_config.NumberColumn("Expected", format="%.0f"),
                    "ratio": st.column_config.NumberColumn("x expected", format="%.1fx"),
                    "severity": "Severity",
                    "also_flagged_by_rule": st.column_config.CheckboxColumn("3x rule too"),
                    "incident_address": "Busiest address",
                })

# ================================================================================
with slow_tab:
    st.markdown("The model predicts **how long each request should take** from its type, agency, borough "
                "and time. Requests far above that prediction become warnings.")
    if SLOW_NOTE:
        st.caption(":material/info: " + SLOW_NOTE)
    try:
        evaluation, importance = data.load_model_quality()
        rmse = data.rmse(evaluation)
        sample = data.load_closing_sample()
        counts = data.load_threshold_counts().set_index("z")
    except Exception as err:
        st.warning("The closing-time model tables are not available yet.")
        st.caption(str(err))
    else:
        c1, c2 = st.columns([2.2, 1], vertical_alignment="bottom")
        with c1:
            z = st.select_slider(
                "Warning line: how much slower than predicted?",
                options=data.Z_STEPS, value=2.5,
                format_func=lambda v: f"{v:g} errors (~{(2.718281828 ** (v * rmse)):.0f}x)",
                help="Measured in the model's typical errors. Our setting is 2.5, about 12x slower than predicted. "
                     "Drag it to see how many requests would be flagged.")
        with c2:
            n_warn = int(counts.loc[z, "warnings"]) if z in counts.index else 0
            n_all = int(counts["requests"].iloc[0]) if len(counts) else 0
            st.metric("Warnings at this setting", f"{n_warn:,}",
                      f"{n_warn / n_all:.1%} of {n_all:,} requests" if n_all else None,
                      delta_color="off", delta_arrow="off", border=True)
        st.altair_chart(charts.closing_scatter(sample, z, rmse, data.MIN_EXTRA_HOURS), width="stretch")
        st.caption(f"Each dot is a request (random sample of {len(sample):,}). Dots above the orange line are warnings. "
                   "Both axes use a log scale, so each step is 10x.")

        st.divider()
        st.subheader("Try it: how long should a request take?")
        st.caption("Describe a request and the real model predicts its closing time.")
        try:
            types, channels = data.load_predictor_options()
        except Exception as err:
            st.caption(f"Predictor not available: {err}")
        else:
            p1, p2, p3 = st.columns([1.6, 1, 1])
            ctype_p = p1.selectbox("Complaint type", types["complaint_type"].tolist(), key="try_type")
            boro_p = p2.selectbox("Borough", list(BOROUGH_CENTERS), format_func=str.title, key="try_boro")
            chan_p = p3.selectbox("Reported by", channels, format_func=lambda c: str(c).title(), key="try_chan")
            q1, q2 = st.columns([2, 1.2])
            hour_p = q1.slider("Hour reported", 0, 23, 10, format="%d:00", key="try_hour")
            dow_names = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
            day_p = q2.segmented_control("Day", dow_names, default="Tue", key="try_day") or "Tue"
            dow = dow_names.index(day_p) + 1  # BigQuery: 1 = Sunday
            row = types[types["complaint_type"] == ctype_p].iloc[0].to_dict()
            row.update(borough=boro_p, channel=chan_p, created_dow=dow,
                       day_type="weekend" if day_p in ("Sat", "Sun") else "weekday")
            try:
                curve = data.predict_by_hour(row)
                pred_h = float(curve.loc[curve["created_hour"] == hour_p, "predicted_hours"].iloc[0])
                typical = float(row["typical_hours"])
                r1, r2 = st.columns([1, 2.2], gap="large")
                with r1:
                    st.metric("Model predicts", _fmt_hours(pred_h), border=True,
                              help="Typical miss is about 2x either way.")
                    st.metric(f"Typical {ctype_p}", _fmt_hours(typical), border=True,
                              help="Median closing time of this complaint type in the training data.")
                    st.caption(f"Handled by {row['agency']}. A request taking over ~{_fmt_hours(pred_h * 12)} "
                               "would raise a warning.")
                with r2:
                    st.altair_chart(charts.hour_curve(curve, hour_p, typical), width="stretch")
                    st.caption("Same request, reported at different hours of the day.")
            except Exception as err:
                st.caption(f"Prediction failed: {err}")

        slow = view[view["warning_type"].isin(["SLOW_CLOSE", "RUNNING_LATE"])]
        if not slow.empty:
            left, right = st.columns(2, gap="large")
            with left:
                st.subheader("Which agencies?")
                by_agency = slow.groupby("agency").size().rename("warnings").reset_index()
                st.altair_chart(charts.hbar(by_agency, "agency", "warnings", "Warnings", color=MODEL, n=8),
                                width="stretch")
            with right:
                st.subheader("Still open vs. closed")
                by_state = slow.assign(kind=slow["warning_type"].map(WARNING_LABELS)) \
                    .groupby("kind").size().rename("warnings").reset_index()
                st.altair_chart(charts.hbar(by_state, "kind", "warnings", "Warnings", color=MODEL),
                                width="stretch")
            with st.expander("See the data"):
                table = slow.assign(status=slow["warning_type"].map({"SLOW_CLOSE": "Closed", "RUNNING_LATE": "Still open"})) \
                    .sort_values("ratio", ascending=False)
                st.dataframe(
                    table[["warning_date", "status", "complaint_type", "agency", "borough", "actual_value",
                           "expected_value", "ratio", "severity", "incident_address", "request_id"]].head(1000),
                    hide_index=True, width="stretch",
                    column_config={
                        "warning_date": st.column_config.DateColumn("Created", format="ddd MMM D"),
                        "status": "Status", "complaint_type": "Complaint type", "agency": "Agency",
                        "borough": "Borough",
                        "actual_value": st.column_config.NumberColumn("Hours", format="%.0f"),
                        "expected_value": st.column_config.NumberColumn("Expected hours", format="%.0f"),
                        "ratio": st.column_config.NumberColumn("x expected", format="%.0fx"),
                        "severity": "Severity", "incident_address": "Address", "request_id": "Request",
                    })
                st.download_button("Download CSV", table.to_csv(index=False).encode(),
                                   file_name=f"slow_requests_{start}_{end}.csv", mime="text/csv")

# ================================================================================
with how_tab:
    st.subheader("From 311 calls to warnings")
    st.graphviz_chart(
        """
        digraph {
          rankdir=LR; bgcolor="transparent"; nodesep=0.35; ranksep=0.45;
          node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=12,
                color="#d0d7e2", fillcolor="#ffffff", margin="0.18,0.10"];
          edge [color="#9aa5b5", arrowsize=0.7];
          api   [label="NYC Open Data\\n311 API"];
          air   [label="Airflow on Astro\\ndaily load"];
          bq    [label="BigQuery\\nraw → staging → marts\\n(dbt)"];
          m1    [label="Spike model\\nARIMA_PLUS", fillcolor="#fde3d6", color="#f47230"];
          m2    [label="Closing-time model\\nboosted tree", fillcolor="#fde3d6", color="#f47230"];
          warn  [label="ml_warnings", fillcolor="#e3eefc", color="#257de0"];
          dash  [label="This dashboard", fillcolor="#e3eefc", color="#257de0"];
          api -> air -> bq; bq -> m1; bq -> m2; m1 -> warn; m2 -> warn; warn -> dash;
        }
        """,
        width="stretch",
    )

    s1, s2, s3 = st.columns(3, gap="medium")
    for col, num, title, text in [
        (s1, "1", "Learn what's normal",
         "Each model studies months of history: the weekly rhythm, holidays, and how long each kind of request takes."),
        (s2, "2", "Compare today",
         "Every new day and every new request is compared with what the model expected."),
        (s3, "3", "Warn when it's far off",
         "Only big gaps become warnings, so the list stays short enough to act on."),
    ]:
        col.markdown(f"<div class='step'><div class='num'>{num}</div><b>{title}</b><br/>{text}</div>",
                     unsafe_allow_html=True)

    st.write("")
    st.subheader("The two models")
    try:
        evaluation, importance = data.load_model_quality()
        closing_acc = data.load_closing_accuracy()
    except Exception as err:
        evaluation = importance = closing_acc = None
        st.caption(f"Closing-time model tables not available: {err}")
    try:
        backtest = data.load_backtest_summary()
    except Exception:
        backtest = None

    a, b = st.columns(2, gap="large")
    with a, st.container(border=True):
        st.markdown("#### :orange[Spike model] · ARIMA_PLUS")
        st.markdown(
            "**What it does:** learns each borough's normal daily count for each complaint type, "
            "then flags days far above it.\n\n"
            "**Why this model:** daily counts are a *time series* with a weekly rhythm, holidays and slow trends. "
            "ARIMA_PLUS is built for exactly that, handles hundreds of series at once, gives an expected *range* "
            "(perfect for spotting outliers), and runs inside BigQuery."
        )
        if backtest is not None and pd.notna(backtest["model_miss"]):
            st.markdown(f"**How accurate:** on {int(backtest['series'])} series over the last 14 days it never saw:")
            st.altair_chart(charts.compare_bars([
                ("ARIMA_PLUS", float(backtest["model_miss"])),
                ("Same as last week", float(backtest["naive_miss"])),
            ]), width="stretch")
            st.caption(f"Typical miss per day (lower is better). "
                       f"{float(backtest['inside_range']):.0%} of real days landed inside the model's range.")
        else:
            st.caption("Accuracy: run `dbt build -s ml_freq_backtest` to measure it.")
    with b, st.container(border=True):
        st.markdown("#### :orange[Closing-time model] · Boosted tree")
        st.markdown(
            "**What it does:** predicts how many hours a request should take from its type, agency, borough, "
            "channel and time, then flags requests far slower than that.\n\n"
            "**Why this model:** closing time depends on *combinations* (the same complaint is fast for one agency, "
            "slow for another). Boosted trees learn those combinations well on table data, handle text categories, "
            "and show which inputs matter. A straight-line model misses the combinations."
        )
        if closing_acc is not None and evaluation is not None:
            st.markdown(f"**How accurate:** on {int(closing_acc['requests']):,} recent requests it never saw:")
            st.altair_chart(charts.compare_bars([
                ("Boosted tree", float(closing_acc["model_within_2x"])),
                ("Typical time for the type", float(closing_acc["guess_within_2x"])),
            ]), width="stretch")
            st.caption(f"Share predicted within 2x of the real time (higher is better). "
                       f"Explains {float(evaluation['r2_score']):.0%} of the variation (R²).")

    st.write("")
    st.subheader("Why these models? We tested the alternatives")
    try:
        comp = data.load_model_comparison()
    except Exception:
        comp = None
    if comp is None or comp.empty:
        st.caption("Comparison not built yet: "
                   "`dbt build -s ml_model_comparison --vars '{ml_compare_models: true}'`")
    else:
        st.caption("Every model scored the same way, on data it never saw. ✓ = the model we use.")
        c1, c2 = st.columns(2, gap="large")
        with c1:
            try:
                fair = data.load_fair_test()
            except Exception:
                fair = None
            if fair is not None and not fair.empty:
                f0 = fair.iloc[0]
                st.altair_chart(charts.model_comparison(fair, "within_2x", ".0%",
                                                        "Closing time: predicted within 2x (higher is better)"),
                                width="stretch")
                st.caption(f"Fair test: models trained on earlier months, tested on requests from "
                           f"{f0['test_start']:%b %d}–{f0['test_end']:%b %d} "
                           f"({int(fair['rows_scored'].max()):,} requests; "
                           f"{float(f0['share_still_open']):.0%} of that window still open).")
            else:
                st.altair_chart(charts.model_comparison(comp[comp["task"] == "Closing time"], "within_2x", ".0%",
                                                        "Closing time: predicted within 2x (higher is better)"),
                                width="stretch")
                st.caption("Tested on the last 30 days of closed requests (favours quick ones).")
        with c2:
            st.altair_chart(charts.model_comparison(comp[comp["task"] == "Complaint spikes"], "typical_miss_pct", ".0%",
                                                    "Daily counts: typical miss (lower is better)"),
                            width="stretch")
    with st.expander("Why not other models? (short answers)"):
        st.markdown(
            """
| Model | Why we didn't pick it |
| --- | --- |
| **Linear regression** | Tested (chart above). Treats each input separately, so it misses combinations like "this complaint is slow *for this agency*". |
| **Random forest** | Tested (chart above). Also many trees, but built independently; boosted trees learn from each other's mistakes, which usually helps on data like ours. |
| **Neural network (DNN)** | Needs much more data and tuning, costs more in BigQuery, and is hard to explain to a class. |
| **Simple averages / last week** | Tested (chart above). Easy, but no trend, holidays or range, so it can't tell a real spike from noise. |
| **Prophet / LSTM** | Not in BigQuery: would need a separate server and code. ARIMA_PLUS gives the same trend + weekly + holiday split in SQL. |
| **Isolation forest / k-means** | Flag "strange rows" but don't say what normal is, so a warning can't say "48 vs. 12 expected". |
| **AutoML** | Expensive and slow for a class budget, and a black box. |
            """
        )

    if importance is not None:
        st.write("")
        left, right = st.columns(2, gap="large")
        with left:
            st.subheader("What drives closing time?")
            imp = importance.assign(feature=importance["feature"].str.replace("_", " ").str.capitalize())
            st.altair_chart(charts.hbar(imp, "feature", "attribution", "Importance", fmt=".2f", n=8),
                            width="stretch")
        with right:
            st.subheader("Model vs. simple rule")
            try:
                st.altair_chart(charts.agreement_bars(data.load_agreement(days=days)), width="stretch")
                st.caption("Simple rules: 3x the usual weekday (spikes), slower than 90% of past requests (slow). "
                           "Orange = what only the model catches.")
            except Exception as err:
                st.caption(f"Not available: {err}")
    st.markdown(f"Want the details? Read the [plain-language guide to the models]({DOC_URL}).")
