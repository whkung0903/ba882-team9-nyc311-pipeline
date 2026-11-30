"""Altair charts for the dashboard.

Colour rules (validated with the dataviz palette checker):
- one fixed colour per warning type, never by rank, so filters never repaint;
- "the model" is always orange and "the simple rule" always grey, on every tab;
- magnitude uses one blue ramp, light to dark.
Every chart has hover tooltips, and the numbers are also in a "See the data" table.
"""
import math

import altair as alt
import numpy as np
import pandas as pd

WARNING_TYPES = ["COMPLAINT_SPIKE", "SLOW_CLOSE", "RUNNING_LATE"]
WARNING_LABELS = {
    "COMPLAINT_SPIKE": "Complaint spike",
    "SLOW_CLOSE": "Slow close",
    "RUNNING_LATE": "Running late",
}
WARNING_COLORS = ["#257de0", "#f47230", "#00b894"]  # categorical slots 1-3, in this order
WARNING_RGB = {"COMPLAINT_SPIKE": [37, 125, 224], "SLOW_CLOSE": [244, 114, 48], "RUNNING_LATE": [0, 184, 148]}

BLUE = "#257de0"
BLUE_LIGHT = "#b6d5f8"
BLUE_RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
MODEL = "#f47230"   # anything the model flagged
RULE = "#666666"    # anything the simple rule flagged
BOTH = "#6a4ce2"
QUIET_POINT = "#9dc8f7"
GRID = "#ececec"
TEXT_2 = "#666666"
FONT = "Source Sans Pro, sans-serif"
LOG_TICKS = [0.1, 1, 10, 100, 1000, 10000]


def _style(chart):
    return (
        chart.configure(font=FONT)
        .configure_axis(
            gridColor=GRID, domainColor=GRID, tickColor=GRID,
            labelColor=TEXT_2, titleColor=TEXT_2, labelFontSize=12, titleFontSize=12,
            titleFontWeight="normal",
        )
        .configure_legend(labelColor=TEXT_2, titleColor=TEXT_2, orient="top", labelFontSize=12,
                          symbolSize=120)
        .configure_view(strokeWidth=0)
        .configure_title(anchor="start", fontSize=14, color="#191919")
    )


def _type_color(legend=True) -> alt.Color:
    return alt.Color(
        "type_label:N",
        title=None,
        legend=alt.Legend(orient="bottom", direction="horizontal") if legend else None,
        scale=alt.Scale(domain=[WARNING_LABELS[t] for t in WARNING_TYPES], range=WARNING_COLORS),
    )


# ---- overview -----------------------------------------------------------------
def top_complaint_types(df: pd.DataFrame, n: int = 8) -> alt.Chart:
    counts = df.groupby(["complaint_type", "warning_type"]).size().rename("warnings").reset_index()
    top = counts.groupby("complaint_type")["warnings"].sum().nlargest(n).index
    counts = counts[counts["complaint_type"].isin(top)].copy()
    counts["type_label"] = counts["warning_type"].map(WARNING_LABELS)
    counts["order"] = counts["warning_type"].map({t: i for i, t in enumerate(WARNING_TYPES)})
    chart = (
        alt.Chart(counts)
        .mark_bar(cornerRadiusEnd=4, stroke="white", strokeWidth=2, height=18)
        .encode(
            y=alt.Y("complaint_type:N", title=None, sort=list(top), axis=alt.Axis(labelLimit=180, domain=False, ticks=False)),
            x=alt.X("sum(warnings):Q", title=None, axis=alt.Axis(tickCount=4)),
            color=_type_color(),
            order=alt.Order("order:Q"),
            tooltip=[
                alt.Tooltip("complaint_type:N", title="Complaint type"),
                alt.Tooltip("type_label:N", title="Warning"),
                alt.Tooltip("warnings:Q", title="Count"),
            ],
        )
        .properties(height=alt.Step(34))
    )
    return _style(chart)


# ---- complaint spikes ---------------------------------------------------------
def spike_heatmap(spikes: pd.DataFrame, n_types: int = 12) -> alt.Chart:
    """Borough x complaint type, coloured by number of spike days. Click a square to select it."""
    counts = spikes.groupby(["complaint_type", "borough"]).size().rename("spike_days").reset_index()
    top = counts.groupby("complaint_type")["spike_days"].sum().nlargest(n_types).index
    counts = counts[counts["complaint_type"].isin(top)]
    boroughs = sorted(counts["borough"].unique())
    cell = alt.selection_point(name="cell", fields=["borough", "complaint_type"], on="click",
                               clear="dblclick")
    base = alt.Chart(counts).encode(
        x=alt.X("borough:N", title=None, sort=boroughs,
                axis=alt.Axis(orient="top", labelAngle=0, domain=False, ticks=False,
                              labelExpr="upper(slice(datum.label, 0, 1)) + lower(slice(datum.label, 1))")),
        y=alt.Y("complaint_type:N", title=None, sort=list(top),
                axis=alt.Axis(labelLimit=200, domain=False, ticks=False)),
    )
    squares = base.mark_rect(cornerRadius=4, stroke="white", strokeWidth=3).encode(
        color=alt.Color("spike_days:Q", title="Spike days",
                        scale=alt.Scale(range=BLUE_RAMP[1:], zero=False),
                        legend=alt.Legend(orient="bottom", gradientLength=180)),
        opacity=alt.condition(cell, alt.value(1), alt.value(0.35)),
        tooltip=[
            alt.Tooltip("complaint_type:N", title="Complaint type"),
            alt.Tooltip("borough:N", title="Borough"),
            alt.Tooltip("spike_days:Q", title="Spike days"),
        ],
    ).add_params(cell)
    labels = base.mark_text(fontSize=12, fontWeight="bold").encode(
        text="spike_days:Q",
        color=alt.condition(alt.datum.spike_days >= counts["spike_days"].quantile(0.5),
                            alt.value("white"), alt.value("#191919")),
    )
    return _style((squares + labels).properties(height=alt.Step(32), width="container"))


def spike_series(series: pd.DataFrame, title: str) -> alt.Chart:
    """Observed daily count, the model's normal range, and the days each method flagged.
    Expects boolean columns `model_flag` and `rule_alert_flag`."""
    top = float(max(series["complaint_count"].max(), series["upper_bound"].max(), 1)) * 1.18
    base = alt.Chart(series).encode(
        x=alt.X("complaint_date:T", title=None, axis=alt.Axis(format="%b %d", labelAngle=0, grid=False))
    )
    band = base.mark_area(color=BLUE_LIGHT, opacity=0.7).encode(
        y=alt.Y("lower_bound:Q", title="Requests per day", scale=alt.Scale(domain=[0, top], nice=False)),
        y2="upper_bound:Q",
    )
    line = base.mark_line(color=BLUE, strokeWidth=2).encode(y="complaint_count:Q")
    hover = alt.selection_point(name="hover", fields=["complaint_date"], nearest=True,
                                on="pointerover", clear="pointerout", empty=False)
    rule = base.mark_rule(color="#bbbbbb").encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[
            alt.Tooltip("complaint_date:T", title="Date", format="%a %b %d"),
            alt.Tooltip("complaint_count:Q", title="Requests"),
            alt.Tooltip("expected_count:Q", title="Model expected", format=".0f"),
            alt.Tooltip("anomaly_probability:Q", title="How unusual (0-1)", format=".3f"),
        ],
    ).add_params(hover)

    flags = pd.concat([
        series[series["model_flag"]].assign(flag="Model spike"),
        series[series["rule_alert_flag"]].assign(flag="3x rule alert"),
    ])
    layers = [band, line, rule]
    if not flags.empty:
        domain = ["Model spike", "3x rule alert"]
        marks = alt.Chart(flags).encode(
            x="complaint_date:T",
            y="complaint_count:Q",
            color=alt.Color("flag:N", title=None, scale=alt.Scale(domain=domain, range=[MODEL, RULE])),
            shape=alt.Shape("flag:N", title=None, scale=alt.Scale(domain=domain, range=["circle", "triangle-down"])),
            tooltip=[
                alt.Tooltip("complaint_date:T", title="Date", format="%a %b %d"),
                alt.Tooltip("flag:N", title="Flagged by"),
                alt.Tooltip("complaint_count:Q", title="Requests"),
                alt.Tooltip("expected_count:Q", title="Model expected", format=".0f"),
            ],
        )
        point = dict(size=120, filled=True, stroke="white", strokeWidth=2, opacity=1)
        layers.append(marks.transform_filter(alt.datum.flag == "Model spike").mark_point(**point))
        # the rule marker sits just above the point, so a day both methods flag shows both
        layers.append(marks.transform_filter(alt.datum.flag == "3x rule alert").mark_point(yOffset=-17, **point))
    return _style(alt.layer(*layers).properties(height=400, title=title))


# ---- slow requests ------------------------------------------------------------
def closing_scatter(sample: pd.DataFrame, z: float, rmse: float, min_extra: float) -> alt.Chart:
    """Predicted vs actual hours (log-log). Points above the orange curve are warnings."""
    df = sample.copy()
    df["status"] = np.where(
        (df["residual_z"] >= z) & (df["extra_hours"] >= min_extra), "Warning", "Normal"
    )
    df["state"] = np.where(df["is_open_as_of"], "still open (hours so far)", "closed")
    lo = max(0.1, float(df["predicted_hours"].quantile(0.001)))
    hi = float(max(df["predicted_hours"].max(), 1.0))
    ymax = float(df["observed_hours"].max())
    xs = np.geomspace(lo, hi, 80)
    lines = pd.concat([
        pd.DataFrame({"predicted_hours": xs, "observed_hours": xs, "line": "Same as predicted"}),
        pd.DataFrame({
            "predicted_hours": xs,
            "observed_hours": np.maximum((1 + xs) * math.exp(z * rmse) - 1, xs + min_extra),
            "line": "Warning line",
        }),
    ])
    lines = lines[lines["observed_hours"] <= ymax * 1.5]
    log_x = alt.Scale(type="log", domain=[lo, hi])
    log_y = alt.Scale(type="log", domain=[max(0.1, float(df["observed_hours"].min())), ymax * 1.5])
    points = (
        alt.Chart(df)
        .mark_circle(size=26, clip=True)
        .encode(
            x=alt.X("predicted_hours:Q", title="Model's predicted hours to close", scale=log_x,
                    axis=alt.Axis(values=LOG_TICKS, format=",", grid=False)),
            y=alt.Y("observed_hours:Q", title="Actual hours", scale=log_y,
                    axis=alt.Axis(values=LOG_TICKS, format=",")),
            color=alt.Color("status:N", title=None,
                            scale=alt.Scale(domain=["Normal", "Warning"], range=[QUIET_POINT, MODEL])),
            opacity=alt.condition(alt.datum.status == "Warning", alt.value(0.95), alt.value(0.45)),
            order=alt.Order("status:N", sort="ascending"),
            tooltip=[
                alt.Tooltip("complaint_type:N", title="Complaint type"),
                alt.Tooltip("agency:N", title="Agency"),
                alt.Tooltip("state:N", title="Status"),
                alt.Tooltip("predicted_hours:Q", title="Predicted hours", format=",.0f"),
                alt.Tooltip("observed_hours:Q", title="Actual hours", format=",.0f"),
                alt.Tooltip("residual_z:Q", title="Typical errors slower", format=".1f"),
            ],
        )
    )
    guide = (
        alt.Chart(lines)
        .mark_line(strokeWidth=2, strokeDash=[6, 4], clip=True)
        .encode(
            x=alt.X("predicted_hours:Q", scale=log_x),
            y=alt.Y("observed_hours:Q", scale=log_y),
            color=alt.Color("line:N", title=None, legend=None,
                            scale=alt.Scale(domain=["Same as predicted", "Warning line"], range=["#999999", MODEL])),
            detail="line:N",
        )
    )
    end = lines.groupby("line").tail(1)
    tags = (
        alt.Chart(end)
        .mark_text(align="right", dx=-4, dy=-8, fontSize=12, fontWeight="bold")
        .encode(
            x=alt.X("predicted_hours:Q", scale=log_x), y=alt.Y("observed_hours:Q", scale=log_y),
            text="line:N",
            color=alt.Color("line:N", legend=None,
                            scale=alt.Scale(domain=["Same as predicted", "Warning line"], range=["#999999", MODEL])),
        )
    )
    return _style(alt.layer(points, guide, tags).resolve_scale(color="independent").properties(height=520))


def hbar(df: pd.DataFrame, category: str, value: str, value_title: str, color: str = BLUE,
         fmt: str = ",.0f", n: int | None = None) -> alt.Chart:
    """Simple sorted horizontal bar with the value printed at the end of each bar."""
    d = df.nlargest(n, value) if n else df
    order = list(d.sort_values(value, ascending=False)[category])
    base = alt.Chart(d).encode(
        y=alt.Y(f"{category}:N", title=None, sort=order, axis=alt.Axis(labelLimit=200, domain=False, ticks=False)),
        x=alt.X(f"{value}:Q", title=None, axis=None),
        tooltip=[alt.Tooltip(f"{category}:N", title=category.replace("_", " ").title()),
                 alt.Tooltip(f"{value}:Q", title=value_title, format=fmt)],
    )
    bars = base.mark_bar(color=color, cornerRadiusEnd=4, height=18)
    text = base.mark_text(align="left", dx=6, fontSize=12, color=TEXT_2).encode(
        text=alt.Text(f"{value}:Q", format=fmt))
    return _style((bars + text).properties(height=alt.Step(34)))


# ---- how it works -------------------------------------------------------------
def agreement_bars(df: pd.DataFrame) -> alt.Chart:
    """For each check: flagged by both, only the model, only the simple rule."""
    long = df.melt(id_vars="check_name", value_vars=["model_only", "both_flag", "rule_only"],
                   var_name="who", value_name="count")
    names = {"model_only": "Only the model", "both_flag": "Both", "rule_only": "Only the simple rule"}
    long["who"] = long["who"].map(names)
    long["order"] = long["who"].map({v: i for i, v in enumerate(names.values())})
    long["share"] = long["count"] / long.groupby("check_name")["count"].transform("sum")
    domain = list(names.values())
    bars = (
        alt.Chart(long)
        .mark_bar(stroke="white", strokeWidth=2, height=34, cornerRadius=4)
        .encode(
            y=alt.Y("check_name:N", title=None, axis=alt.Axis(domain=False, ticks=False, labelFontSize=13)),
            x=alt.X("count:Q", stack="normalize", title=None, axis=alt.Axis(format="%", tickCount=5)),
            color=alt.Color("who:N", title=None, scale=alt.Scale(domain=domain, range=[MODEL, BOTH, RULE])),
            order=alt.Order("order:Q"),
            tooltip=[alt.Tooltip("check_name:N", title="Check"), alt.Tooltip("who:N", title="Flagged by"),
                     alt.Tooltip("count:Q", title="Count", format=","),
                     alt.Tooltip("share:Q", title="Share", format=".0%")],
        )
    )
    long = long.sort_values(["check_name", "order"])
    long["mid"] = long.groupby("check_name")["share"].cumsum() - long["share"] / 2
    text = (
        alt.Chart(long[long["share"] >= 0.08])
        .mark_text(color="white", fontWeight="bold", fontSize=12)
        .encode(y="check_name:N", x=alt.X("mid:Q"), text=alt.Text("share:Q", format=".0%"))
    )
    return _style((bars + text).properties(height=alt.Step(64)))
