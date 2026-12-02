"""GenAI weekly summary: turn a week of mart numbers into a short written briefing.

Phase 3 of the project ("GenAI-based pipelines that augment your data"):

    marts / ml tables --(SQL)--> weekly metrics --(Gemini, structured output)--> nyc311_genai.weekly_summary

1. `collect_metrics` runs a few small SQL queries against the marts and the
   ML warnings for the latest complete week (7 days ending on the marts'
   reporting cutoff date) and the week before it.
2. `generate_summary` sends those numbers to Gemini with a system prompt and a
   Pydantic response schema, so the reply is always the same JSON shape.
3. `write_summary` stores one row per week in BigQuery. Re-running a week
   replaces that week's row, so a run can be cleared and re-run safely.

The model only sees the aggregated numbers we give it (no raw requests), and
the exact input is stored next to the output (`metrics_json`) so every summary
can be checked against the data it was written from.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone

from google.cloud import bigquery
from pydantic import BaseModel, Field

GENAI_DATASET = os.getenv("GENAI_DATASET", "nyc311_genai")
GENAI_MODEL = os.getenv("GENAI_MODEL", "gemini-3.8-flash")
GENAI_LOCATION = os.getenv("GENAI_LOCATION", "global")
# Datasets the metrics are read from (dbt's +schema suffixes on the `nyc311` base).
MARTS_DATASET = os.getenv("MARTS_DATASET", "nyc311_marts")
ML_DATASET = os.getenv("ML_DATASET", "nyc311_ml")

SUMMARY_TABLE = "weekly_summary"
# Bump when the prompt or the response schema changes, so old and new rows can be told apart.
PROMPT_VERSION = "v2"  # v2: all-agency totals, top agencies labelled as a subset


# ---- response schema ------------------------------------------------------------
class WeeklySummary(BaseModel):
    headline: str = Field(description="One sentence, at most 20 words, with the single most important change this week.")
    overview: str = Field(description="Two to three sentences summarizing overall volume, closing performance and warnings.")
    key_findings: list[str] = Field(
        description="Three to five short bullet points, each citing at least one number from the data."
    )
    watch_list: list[str] = Field(
        description="One to three things operations staff should keep an eye on next week, based only on the data."
    )


SYSTEM_PROMPT = """
You are an analyst writing a weekly briefing on NYC 311 service requests for
city operations managers who glance at a dashboard.

Rules:
- Use only the numbers in the JSON you are given. Never invent figures, causes or events.
- When you mention a change, give both weeks' numbers or the percent change.
- Lists named top_N or biggest_* are subsets: never present their sums as citywide totals.
  Use totals and all_agencies_flow_total for citywide figures.
- If something looks unusual, say it is worth checking rather than explaining why it happened.
- Plain English, no jargon, no markdown.
""".strip()


# ---- 1. metrics -----------------------------------------------------------------
def _rows(client: bigquery.Client, sql: str, params: list) -> list[dict]:
    config = bigquery.QueryJobConfig(query_parameters=params)
    rows = client.query(sql, job_config=config).result()
    return [_jsonable(dict(r)) for r in rows]


def _jsonable(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        if isinstance(v, (date, datetime)):
            v = v.isoformat()
        elif isinstance(v, float):
            v = round(v, 3)
        elif v is not None and not isinstance(v, (int, str, bool)):
            v = float(v)  # NUMERIC/Decimal
        out[k] = v
    return out


def week_bounds(week_end: date) -> dict[str, date]:
    """This week = the 7 days ending on week_end; previous week = the 7 days before."""
    return {
        "week_start": week_end - timedelta(days=6),
        "week_end": week_end,
        "prev_start": week_end - timedelta(days=13),
        "prev_end": week_end - timedelta(days=7),
    }


def latest_cutoff(client: bigquery.Client, project: str) -> date:
    """The marts' 'today': the latest complete day (see dbt/macros/as_of_date.sql)."""
    sql = f"select max(reporting_cutoff_date) as d from `{project}.{MARTS_DATASET}.fct_daily_alerts`"
    return list(client.query(sql).result())[0]["d"]


def collect_metrics(client: bigquery.Client, project: str, week_end: date) -> dict:
    """Small, aggregated numbers for one week vs. the week before."""
    b = week_bounds(week_end)
    marts = f"`{project}.{MARTS_DATASET}"
    ml = f"`{project}.{ML_DATASET}"
    params = [bigquery.ScalarQueryParameter(k, "DATE", v) for k, v in b.items()]

    def q(sql: str) -> list[dict]:
        # only pass the parameters this query actually uses
        return _rows(client, sql, [p for p in params if f"@{p.name}" in sql])

    week_case = """
        case when {col} between @week_start and @week_end then 'this_week'
             when {col} between @prev_start and @prev_end then 'prev_week' end
    """

    totals = q(f"""
        select {week_case.format(col='complaint_date')} as week,
               sum(complaint_count) as requests,
               countif(alert_flag) as rule_spike_alerts
        from {marts}.fct_daily_alerts`
        where complaint_date between @prev_start and @week_end
        group by week order by week desc
    """)

    by_borough = q(f"""
        select borough,
               sum(if(complaint_date >= @week_start, complaint_count, 0)) as this_week,
               sum(if(complaint_date <= @prev_end, complaint_count, 0)) as prev_week
        from {marts}.fct_daily_alerts`
        where complaint_date between @prev_start and @week_end
        group by borough order by this_week desc
    """)

    top_types = q(f"""
        select complaint_type,
               sum(if(complaint_date >= @week_start, complaint_count, 0)) as this_week,
               sum(if(complaint_date <= @prev_end, complaint_count, 0)) as prev_week
        from {marts}.fct_daily_alerts`
        where complaint_date between @prev_start and @week_end
        group by complaint_type order by this_week desc limit 8
    """)

    biggest_spikes = q(f"""
        select complaint_date, borough, complaint_type, complaint_count,
               historical_median, round(ratio_to_baseline, 1) as ratio_to_baseline, top_address
        from {marts}.fct_daily_alerts`
        where complaint_date between @week_start and @week_end and alert_flag
        order by complaint_count - coalesce(historical_median, 0) desc limit 5
    """)

    agency_totals = q(f"""
        select sum(created_count) as created,
               sum(closed_count) as closed,
               sum(net_flow) as net_flow
        from {marts}.fct_agency_daily_flow`
        where activity_date between @week_start and @week_end
    """)

    agencies = q(f"""
        select agency,
               sum(created_count) as created,
               sum(closed_count) as closed,
               sum(net_flow) as net_flow,
               any_value(cumulative_backlog having max activity_date) as backlog_end_of_week
        from {marts}.fct_agency_daily_flow`
        where activity_date between @week_start and @week_end
        group by agency order by created desc limit 6
    """)

    overdue = q(f"""
        select count(*) as open_requests,
               countif(is_overdue) as overdue_past_p90,
               countif(age_bucket = '30+ days') as open_30_plus_days
        from {marts}.fct_overdue_requests`
    """)

    chronic_hotspots = q(f"""
        select borough, complaint_type, hotspot_key, complaints_72h, complaints_30d
        from {marts}.fct_hotspots`
        where chronic_flag
        order by complaints_30d desc limit 5
    """)

    ml_warnings = q(f"""
        select warning_type, severity, count(*) as warnings
        from {ml}.ml_warnings`
        where warning_date between @week_start and @week_end
        group by warning_type, severity order by warnings desc
    """)

    return {
        "week_start": b["week_start"].isoformat(),
        "week_end": b["week_end"].isoformat(),
        "previous_week": f"{b['prev_start'].isoformat()} to {b['prev_end'].isoformat()}",
        "totals": totals,
        "requests_by_borough": by_borough,
        "top_complaint_types": top_types,
        "biggest_rule_based_spikes": biggest_spikes,
        "all_agencies_flow_total": agency_totals,
        "top_6_agencies_by_volume": agencies,
        "open_and_overdue_requests_now": overdue,
        "chronic_hotspots": chronic_hotspots,
        "ml_warnings_this_week": ml_warnings,
    }


# ---- 2. Gemini ------------------------------------------------------------------
def build_prompt(metrics: dict) -> str:
    return (
        f"Write the briefing for the week {metrics['week_start']} to {metrics['week_end']}, "
        f"compared with the previous week ({metrics['previous_week']}).\n\n"
        f"DATA (JSON):\n{json.dumps(metrics, indent=1)}"
    )


def generate_summary(metrics: dict, project: str, credentials=None) -> WeeklySummary:
    from google import genai
    from google.genai import types

    client = genai.Client(
        enterprise=True,  # Vertex AI / Agent Platform in our GCP project, billed to course credits
        project=project,
        location=GENAI_LOCATION,
        credentials=credentials,
    )
    response = client.models.generate_content(
        model=GENAI_MODEL,
        contents=build_prompt(metrics),
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0.2,
            response_mime_type="application/json",
            response_schema=WeeklySummary,
        ),
    )
    if isinstance(response.parsed, WeeklySummary):
        return response.parsed
    return WeeklySummary.model_validate_json(response.text)


# ---- 3. BigQuery ----------------------------------------------------------------
SUMMARY_SCHEMA = [
    bigquery.SchemaField("week_start", "DATE", mode="REQUIRED"),
    bigquery.SchemaField("week_end", "DATE", mode="REQUIRED"),
    bigquery.SchemaField("headline", "STRING"),
    bigquery.SchemaField("overview", "STRING"),
    bigquery.SchemaField("key_findings", "STRING", mode="REPEATED"),
    bigquery.SchemaField("watch_list", "STRING", mode="REPEATED"),
    bigquery.SchemaField("metrics_json", "STRING", description="Exact input given to the model"),
    bigquery.SchemaField("model", "STRING"),
    bigquery.SchemaField("prompt_version", "STRING"),
    bigquery.SchemaField("generated_at", "TIMESTAMP", mode="REQUIRED"),
]


def summary_row(summary: WeeklySummary, metrics: dict, generated_at: datetime | None = None) -> dict:
    return {
        "week_start": metrics["week_start"],
        "week_end": metrics["week_end"],
        **summary.model_dump(),
        "metrics_json": json.dumps(metrics),
        "model": GENAI_MODEL,
        "prompt_version": PROMPT_VERSION,
        "generated_at": (generated_at or datetime.now(timezone.utc)).isoformat(),
    }


def write_summary(client: bigquery.Client, project: str, location: str, row: dict) -> str:
    """Replace this week's row (delete + load job; no streaming buffer to block the delete)."""
    dataset = bigquery.Dataset(f"{project}.{GENAI_DATASET}")
    dataset.location = location
    client.create_dataset(dataset, exists_ok=True)

    table_id = f"{project}.{GENAI_DATASET}.{SUMMARY_TABLE}"
    table = bigquery.Table(table_id, schema=SUMMARY_SCHEMA)
    table.description = "One GenAI-written briefing per week of NYC 311 data (dags/nyc311_genai_summary.py)."
    client.create_table(table, exists_ok=True)

    client.query(
        f"delete from `{table_id}` where week_end = @week_end",
        job_config=bigquery.QueryJobConfig(
            query_parameters=[bigquery.ScalarQueryParameter("week_end", "DATE", row["week_end"])]
        ),
    ).result()

    job = client.load_table_from_json(
        [row],
        table_id,
        job_config=bigquery.LoadJobConfig(
            schema=SUMMARY_SCHEMA, write_disposition=bigquery.WriteDisposition.WRITE_APPEND
        ),
    )
    job.result()
    return table_id
