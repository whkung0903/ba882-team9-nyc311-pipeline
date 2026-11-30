"""Altair charts for the dashboard.

Colours follow one fixed mapping per warning type (never by rank), so a filter
that hides a type never repaints the others. Validated as a set (CVD-safe in
this order); because two of them are light on white, every chart sits next to
a table with the same numbers.
"""
import altair as alt
import pandas as pd

WARNING_TYPES = ["COMPLAINT_SPIKE", "SLOW_CLOSE", "RUNNING_LATE"]
WARNING_LABELS = {
    "COMPLAINT_SPIKE": "Complaint spike",
    "SLOW_CLOSE": "Slow close",
    "RUNNING_LATE": "Running late",
}
WARNING_COLORS = ["#257de0", "#f47230", "#00b894"]  # categorical slots 1-3, in this order

ACTUAL = "#257de0"        # the observed count
EXPECTED_BAND = "#b6d5f8"  # same hue, light step: the model's normal range
MODEL_FLAG = "#f47230"    # model spike marker
RULE_FLAG = "#666666"     # 3x-rule marker (neutral ink + its own shape)
GRID = "#e6e6e6"
TEXT_2 = "#666666"


def _style(chart: alt.Chart) -> alt.Chart:
    return (
        chart.configure_axis(
            gridColor=GRID, domainColor=GRID, tickColor=GRID,
            labelColor=TEXT_2, titleColor=TEXT_2, labelFontSize=12, titleFontSize=12,
        )
        .configure_legend(labelColor=TEXT_2, titleColor=TEXT_2, orient="top", labelFontSize=12)
        .configure_view(strokeWidth=0)
    )


def _type_color(title=None, legend=True) -> alt.Color:
    return alt.Color(
        "type_label:N",
        title=title,
        legend=alt.Legend() if legend else None,
        scale=alt.Scale(
            domain=[WARNING_LABELS[t] for t in WARNING_TYPES], range=WARNING_COLORS
        ),
    )


def warnings_per_day(df: pd.DataFrame) -> alt.Chart:
    """Small multiples: one panel per warning type, each with its own y scale
    (spikes are ~10 a day, slow requests can be hundreds)."""
    daily = (
        df.groupby(["warning_date", "warning_type"]).size().rename("warnings").reset_index()
    )
    daily["type_label"] = daily["warning_type"].map(WARNING_LABELS)
    daily["warning_date"] = pd.to_datetime(daily["warning_date"])
    base = alt.Chart(daily).encode(
        x=alt.X("warning_date:T", title=None, axis=alt.Axis(format="%b %d", labelAngle=0)),
        y=alt.Y("warnings:Q", title=None, axis=alt.Axis(tickCount=3)),
        color=_type_color(legend=False),  # each panel is titled with its type
        tooltip=[
            alt.Tooltip("warning_date:T", title="Date", format="%a %b %d"),
            alt.Tooltip("type_label:N", title="Type"),
            alt.Tooltip("warnings:Q", title="Warnings"),
        ],
    )
    lines = base.mark_line(strokeWidth=2) + base.mark_point(size=64, filled=True, opacity=0)
    chart = (
        lines.properties(height=90)
        .facet(row=alt.Row("type_label:N", title=None, sort=[WARNING_LABELS[t] for t in WARNING_TYPES],
                           header=alt.Header(labelAngle=0, labelAlign="left", labelColor=TEXT_2)))
        .resolve_scale(y="independent")
    )
    return _style(chart)


def top_complaint_types(df: pd.DataFrame, n: int = 10) -> alt.Chart:
    counts = (
        df.groupby(["complaint_type", "warning_type"]).size().rename("warnings").reset_index()
    )
    top = counts.groupby("complaint_type")["warnings"].sum().nlargest(n).index
    counts = counts[counts["complaint_type"].isin(top)].copy()
    counts["type_label"] = counts["warning_type"].map(WARNING_LABELS)
    counts["order"] = counts["warning_type"].map({t: i for i, t in enumerate(WARNING_TYPES)})
    chart = (
        alt.Chart(counts)
        .mark_bar(cornerRadiusEnd=4, stroke="white", strokeWidth=2, height=16)
        .encode(
            y=alt.Y("complaint_type:N", title=None, sort=list(top),
                    axis=alt.Axis(labelLimit=220)),
            x=alt.X("sum(warnings):Q", title="Warnings"),
            color=_type_color(),
            order=alt.Order("order:Q"),
            tooltip=[
                alt.Tooltip("complaint_type:N", title="Complaint type"),
                alt.Tooltip("type_label:N", title="Warning type"),
                alt.Tooltip("warnings:Q", title="Warnings"),
            ],
        )
        .properties(height=max(160, 26 * len(top)))
    )
    return _style(chart)


def spike_series(series: pd.DataFrame, title: str) -> alt.Chart:
    """Observed daily count, the model's normal range, and the days each method flagged."""
    base = alt.Chart(series).encode(
        x=alt.X("complaint_date:T", title=None, axis=alt.Axis(format="%b %d", labelAngle=0))
    )
    top = float(max(series["complaint_count"].max(), series["upper_bound"].max(), 1)) * 1.15
    band = base.mark_area(color=EXPECTED_BAND, opacity=0.6).encode(
        y=alt.Y("lower_bound:Q", title="Requests per day", scale=alt.Scale(domain=[0, top], nice=False)),
        y2="upper_bound:Q",
    )
    line = base.mark_line(color=ACTUAL, strokeWidth=2).encode(y="complaint_count:Q")
    hover = base.mark_point(size=80, opacity=0).encode(
        y="complaint_count:Q",
        tooltip=[
            alt.Tooltip("complaint_date:T", title="Date", format="%a %b %d"),
            alt.Tooltip("complaint_count:Q", title="Requests"),
            alt.Tooltip("expected_count:Q", title="Expected", format=".0f"),
            alt.Tooltip("lower_bound:Q", title="Normal range from", format=".0f"),
            alt.Tooltip("upper_bound:Q", title="to", format=".0f"),
        ],
    )

    flags = pd.concat([
        series[series["is_ml_alert"]].assign(flag="Model spike"),
        series[series["rule_alert_flag"]].assign(flag="3x rule alert"),
    ])
    layers = [band, line, hover]
    if not flags.empty:
        flag_scale = dict(domain=["Model spike", "3x rule alert"])
        marks = alt.Chart(flags).encode(
            x="complaint_date:T",
            y="complaint_count:Q",
            color=alt.Color("flag:N", title=None,
                            scale=alt.Scale(range=[MODEL_FLAG, RULE_FLAG], **flag_scale)),
            shape=alt.Shape("flag:N", title=None,
                            scale=alt.Scale(range=["circle", "triangle-down"], **flag_scale)),
            tooltip=[
                alt.Tooltip("complaint_date:T", title="Date", format="%a %b %d"),
                alt.Tooltip("flag:N", title="Flagged by"),
                alt.Tooltip("complaint_count:Q", title="Requests"),
                alt.Tooltip("expected_count:Q", title="Expected", format=".0f"),
            ],
        )
        point = dict(size=110, filled=True, stroke="white", strokeWidth=2, opacity=1)
        # the rule marker sits just above the point, so a day both methods flag shows both
        layers.append(marks.transform_filter(alt.datum.flag == "Model spike").mark_point(**point))
        layers.append(marks.transform_filter(alt.datum.flag == "3x rule alert").mark_point(yOffset=-16, **point))
    chart = alt.layer(*layers).properties(height=280, title=alt.Title(title, anchor="start", fontSize=14))
    return _style(chart)
