"""Unit tests for include/nyc311/genai_summary.py (no network, no GCP, no LLM call)."""

import json
from datetime import date, datetime, timezone

from include.nyc311.genai_summary import (
    PROMPT_VERSION,
    SUMMARY_SCHEMA,
    WeeklySummary,
    build_prompt,
    summary_row,
    week_bounds,
)

METRICS = {
    "week_start": "2026-11-23",
    "week_end": "2026-11-29",
    "previous_week": "2026-11-16 to 2026-11-22",
    "totals": [{"week": "this_week", "requests": 51234, "rule_spike_alerts": 12}],
}


def test_week_bounds_are_two_back_to_back_weeks():
    b = week_bounds(date(2026, 11, 29))
    assert b == {
        "week_start": date(2026, 11, 23),
        "week_end": date(2026, 11, 29),
        "prev_start": date(2026, 11, 16),
        "prev_end": date(2026, 11, 22),
    }


def test_prompt_contains_dates_and_the_data():
    prompt = build_prompt(METRICS)
    assert "2026-11-23 to 2026-11-29" in prompt
    assert "51234" in prompt


def test_summary_row_matches_bigquery_schema():
    summary = WeeklySummary(
        headline="Requests up 5%",
        overview="Volume rose.",
        key_findings=["Brooklyn +8% (10,000 vs 9,260)"],
        watch_list=["Heat complaints"],
    )
    row = summary_row(summary, METRICS, generated_at=datetime(2026, 11, 30, 17, tzinfo=timezone.utc))
    assert set(row) == {f.name for f in SUMMARY_SCHEMA}
    assert row["week_end"] == "2026-11-29"
    assert row["prompt_version"] == PROMPT_VERSION
    assert json.loads(row["metrics_json"]) == METRICS
    json.dumps(row)  # must be XCom / load-job serialisable


def test_response_schema_parses_model_json():
    text = '{"headline": "h", "overview": "o", "key_findings": ["a", "b"], "watch_list": ["w"]}'
    assert WeeklySummary.model_validate_json(text).key_findings == ["a", "b"]


def test_prompt_warns_that_top_lists_are_subsets():
    from include.nyc311.genai_summary import SYSTEM_PROMPT

    assert "subsets" in SYSTEM_PROMPT
    assert "all_agencies_flow_total" in SYSTEM_PROMPT
