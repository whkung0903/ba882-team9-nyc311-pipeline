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
        legend=alt.Legend(orient="bottom", direction="horizontal", labelLimit=120, columnPadding=10,
                          symbolSize=80) if legend else None,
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


# ---- overview cross-filters ---------------------------------------------------
def daily_bars(df: pd.DataFrame, slow_start=None) -> alt.Chart:
    """Warnings per day, stacked by type. Click a day to filter the rest of the tab."""
    d = df.groupby(["warning_date", "warning_type"]).size().rename("warnings").reset_index()
    d["type_label"] = d["warning_type"].map(WARNING_LABELS)
    d["order"] = d["warning_type"].map({t: i for i, t in enumerate(WARNING_TYPES)})
    d["day"] = pd.to_datetime(d["warning_date"]).dt.strftime("%Y-%m-%d")
    pick = alt.selection_point(name="day", fields=["day"], on="click", clear="dblclick")
    chart = (
        alt.Chart(d)
        .mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3, stroke="white", strokeWidth=1)
        .encode(
            x=alt.X("day:O", title=None, axis=alt.Axis(labelAngle=0, labelExpr="timeFormat(toDate(datum.value), '%b %d')",
                                                        labelOverlap=True, ticks=False, domain=False)),
            y=alt.Y("sum(warnings):Q", title=None, axis=alt.Axis(tickCount=4, domain=False, ticks=False)),
            color=_type_color(legend=False),
            order=alt.Order("order:Q"),
            opacity=alt.condition(pick, alt.value(1), alt.value(0.3)),
            tooltip=[alt.Tooltip("warning_date:T", title="Date", format="%a %b %d"),
                     alt.Tooltip("type_label:N", title="Warning"), alt.Tooltip("warnings:Q", title="Count")],
        )
        .add_params(pick)
        .properties(height=220)
    )
    if slow_start is not None and slow_start > df["warning_date"].min():
        mark = pd.DataFrame({"day": [pd.Timestamp(slow_start).strftime("%Y-%m-%d")],
                             "t": ["slow-request warnings start (last 30 days)"]})
        rule = alt.Chart(mark).mark_rule(color="#666666", strokeDash=[4, 3]).encode(x="day:O")
        tag = alt.Chart(mark).mark_text(align="right", dx=-6, y=8, fontSize=12, color=TEXT_2).encode(
            x="day:O", text="t:N")
        chart = alt.layer(chart, rule, tag)
    return _style(chart)


def borough_bars(df: pd.DataFrame) -> alt.Chart:
    """Warnings per borough, stacked by type. Click a borough to filter the rest of the tab."""
    d = df.groupby(["borough", "warning_type"]).size().rename("warnings").reset_index()
    d["type_label"] = d["warning_type"].map(WARNING_LABELS)
    d["order"] = d["warning_type"].map({t: i for i, t in enumerate(WARNING_TYPES)})
    d["name"] = d["borough"].str.title()
    order = list(d.groupby("name")["warnings"].sum().sort_values(ascending=False).index)
    pick = alt.selection_point(name="boro", fields=["borough"], on="click", clear="dblclick")
    chart = (
        alt.Chart(d)
        .mark_bar(cornerRadiusEnd=4, stroke="white", strokeWidth=2, height=22)
        .encode(
            y=alt.Y("name:N", title=None, sort=order, axis=alt.Axis(domain=False, ticks=False)),
            x=alt.X("sum(warnings):Q", title=None, axis=alt.Axis(tickCount=4)),
            color=_type_color(),
            order=alt.Order("order:Q"),
            opacity=alt.condition(pick, alt.value(1), alt.value(0.3)),
            tooltip=[alt.Tooltip("name:N", title="Borough"), alt.Tooltip("type_label:N", title="Warning"),
                     alt.Tooltip("warnings:Q", title="Count")],
        )
        .add_params(pick)
        .properties(height=alt.Step(36))
    )
    return _style(chart)


# ---- what ARIMA_PLUS learned --------------------------------------------------
def trend_chart(decomp: pd.DataFrame) -> alt.Chart:
    base = alt.Chart(decomp).encode(
        x=alt.X("complaint_date:T", title=None, axis=alt.Axis(format="%b", labelAngle=0, grid=False, tickCount="month")))
    actual = base.mark_line(color=BLUE_LIGHT, strokeWidth=1.5).encode(y=alt.Y("actual:Q", title="Requests per day"))
    trend = base.mark_line(color=BLUE, strokeWidth=3).encode(
        y="trend:Q",
        tooltip=[alt.Tooltip("complaint_date:T", title="Date", format="%b %d"),
                 alt.Tooltip("actual:Q", title="Requests"), alt.Tooltip("trend:Q", title="Trend", format=".1f")])
    return _style((actual + trend).properties(height=230, title="Trend: the slow up-and-down"))


def weekly_pattern(decomp: pd.DataFrame) -> alt.Chart:
    d = decomp.assign(dow=decomp["complaint_date"].dt.dayofweek)
    w = d.groupby("dow")["weekly"].mean().reset_index()
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    w["day"] = w["dow"].map(lambda i: names[i])
    w["side"] = np.where(w["weekly"] >= 0, "Busier than usual", "Quieter than usual")
    chart = (
        alt.Chart(w)
        .mark_bar(cornerRadius=4, width=28)
        .encode(
            x=alt.X("day:N", sort=names, title=None, axis=alt.Axis(labelAngle=0, domain=False, ticks=False)),
            y=alt.Y("weekly:Q", title="Requests vs. average day"),
            color=alt.Color("side:N", title=None, legend=None,
                            scale=alt.Scale(domain=["Busier than usual", "Quieter than usual"], range=[BLUE, "#aaaaaa"])),
            tooltip=[alt.Tooltip("day:N", title="Day"), alt.Tooltip("weekly:Q", title="vs. average", format="+.1f")],
        )
    )
    zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#999999").encode(y="y:Q")
    return _style((chart + zero).properties(height=230, title="Weekly rhythm: which days are busier"))


def backtest_chart(history: pd.DataFrame, backtest: pd.DataFrame, title: str) -> alt.Chart:
    """Last weeks of real counts, then the backtest forecast for the held-out days."""
    start = backtest["complaint_date"].min()
    past = history[(history["complaint_date"] >= start - pd.Timedelta(days=28)) & (history["complaint_date"] < start)][["complaint_date", "complaint_count"]]
    x = alt.X("complaint_date:T", title=None, axis=alt.Axis(format="%b %d", labelAngle=0, grid=False))
    band = alt.Chart(backtest).mark_area(color=MODEL, opacity=0.15).encode(
        x=x, y=alt.Y("lower_bound:Q", title="Requests per day"), y2="upper_bound:Q")
    lines = backtest.melt(id_vars="complaint_date", value_vars=["forecast_count", "naive_count"],
                          var_name="who", value_name="count")
    lines["who"] = lines["who"].map({"forecast_count": "Model forecast", "naive_count": "Simple guess (last week)"})
    guess = alt.Chart(lines).mark_line(strokeWidth=2, strokeDash=[5, 4]).encode(
        x=x, y="count:Q",
        color=alt.Color("who:N", title=None, scale=alt.Scale(
            domain=["Actual", "Model forecast", "Simple guess (last week)"], range=[BLUE, MODEL, "#999999"])),
        tooltip=[alt.Tooltip("complaint_date:T", title="Date", format="%a %b %d"),
                 alt.Tooltip("who:N", title=""), alt.Tooltip("count:Q", title="Requests", format=".0f")])
    actual_all = pd.concat([past, backtest[["complaint_date", "actual_count"]].rename(columns={"actual_count": "complaint_count"})])
    actual_all["who"] = "Actual"
    actual = alt.Chart(actual_all).mark_line(strokeWidth=2.5, point=alt.OverlayMarkDef(size=28, filled=True)).encode(
        x=x, y="complaint_count:Q", color=alt.Color("who:N", title=None),
        tooltip=[alt.Tooltip("complaint_date:T", title="Date", format="%a %b %d"),
                 alt.Tooltip("complaint_count:Q", title="Actual requests")])
    cut = alt.Chart(pd.DataFrame({"d": [start - pd.Timedelta(hours=12)], "t": ["model stops seeing data →"]}))
    rule = cut.mark_rule(color="#999999", strokeDash=[2, 2]).encode(x="d:T")
    tag = cut.mark_text(align="left", dx=6, dy=-4, color=TEXT_2, fontSize=12).encode(x="d:T", y=alt.value(12), text="t:N")
    return _style(alt.layer(band, guess, actual, rule, tag).properties(height=320, title=title))


# ---- "try it" predictor -------------------------------------------------------
def hour_curve(pred: pd.DataFrame, hour: int, typical: float) -> alt.Chart:
    base = alt.Chart(pred).encode(
        x=alt.X("created_hour:Q", title="Hour the request is made",
                scale=alt.Scale(domain=[0, 23]), axis=alt.Axis(values=[0, 3, 6, 9, 12, 15, 18, 21], grid=False,
                labelExpr="datum.value == 0 ? '12am' : datum.value < 12 ? datum.value + 'am' : datum.value == 12 ? '12pm' : (datum.value - 12) + 'pm'")),
        y=alt.Y("predicted_hours:Q", title="Predicted hours to close", scale=alt.Scale(zero=True)),
    )
    line = base.mark_line(color=MODEL, strokeWidth=2.5, interpolate="monotone")
    dots = base.mark_circle(size=40, color=MODEL).encode(
        tooltip=[alt.Tooltip("created_hour:Q", title="Hour"), alt.Tooltip("predicted_hours:Q", title="Predicted hours", format=".1f")])
    sel = alt.Chart(pred[pred["created_hour"] == hour]).mark_circle(size=220, color=MODEL, stroke="white", strokeWidth=3).encode(
        x="created_hour:Q", y="predicted_hours:Q")
    typ = pd.DataFrame({"y": [typical], "t": ["typical for this type"]})
    rule = alt.Chart(typ).mark_rule(color="#999999", strokeDash=[5, 4]).encode(y="y:Q")
    tag = alt.Chart(typ).mark_text(align="left", dy=-7, color=TEXT_2, fontSize=12).encode(
        y="y:Q", x=alt.value(6), text="t:N")
    return _style(alt.layer(rule, line, dots, sel, tag).properties(height=260))


def compare_bars(items: list[tuple[str, float]], fmt: str = ".0%", colors: list[str] | None = None) -> alt.Chart:
    """Two or three labelled bars, e.g. model vs. simple guess, value printed at the end."""
    d = pd.DataFrame(items, columns=["who", "value"])
    colors = colors or [MODEL, "#aaaaaa", "#cccccc"][: len(d)]
    base = alt.Chart(d).encode(
        y=alt.Y("who:N", title=None, sort=list(d["who"]), axis=alt.Axis(domain=False, ticks=False, labelFontSize=13, labelLimit=220)),
        x=alt.X("value:Q", title=None, axis=None, scale=alt.Scale(domain=[0, max(1e-9, float(d["value"].max())) * 1.25])),
    )
    bars = base.mark_bar(cornerRadiusEnd=4, height=26).encode(
        color=alt.Color("who:N", legend=None, scale=alt.Scale(domain=list(d["who"]), range=colors)))
    text = base.mark_text(align="left", dx=6, fontSize=14, fontWeight="bold", color="#191919").encode(
        text=alt.Text("value:Q", format=fmt))
    return _style((bars + text).properties(height=alt.Step(40)))


def model_comparison(df: pd.DataFrame, metric: str, fmt: str, title: str) -> alt.Chart:
    """One bar per model; the chosen model in orange, the alternatives in grey."""
    d = df.dropna(subset=[metric]).copy()
    d["label"] = np.where(d["chosen"], d["model"] + "  ✓", d["model"])
    lower_better = metric != "within_2x"
    order = list(d.sort_values(metric, ascending=lower_better)["label"])
    top = float(d[metric].max()) * 1.3
    base = alt.Chart(d).encode(
        y=alt.Y("label:N", title=None, sort=order, axis=alt.Axis(domain=False, ticks=False, labelFontSize=13, labelLimit=240)),
        x=alt.X(f"{metric}:Q", title=None, axis=None, scale=alt.Scale(domain=[0, top])),
        tooltip=[alt.Tooltip("model:N", title="Model"), alt.Tooltip(f"{metric}:Q", title=title, format=fmt),
                 alt.Tooltip("training_seconds:Q", title="Training time (s)", format=",.0f")],
    )
    bars = base.mark_bar(cornerRadiusEnd=4, height=24).encode(
        color=alt.condition(alt.datum.chosen, alt.value(MODEL), alt.value("#bbbbbb")))
    text = base.mark_text(align="left", dx=6, fontSize=13, fontWeight="bold", color="#191919").encode(
        text=alt.Text(f"{metric}:Q", format=fmt))
    return _style((bars + text).properties(height=alt.Step(38), title=title))
