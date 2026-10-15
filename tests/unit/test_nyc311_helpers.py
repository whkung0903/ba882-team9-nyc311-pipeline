"""Unit tests for include/nyc311 helpers (no network, no GCP)."""

import json
from datetime import date

from include.nyc311.api_client import build_where, fetch_day
from include.nyc311.bq_utils import RAW_FIELDS, RAW_SCHEMA
from include.nyc311.gcs_utils import blob_path
from include.nyc311.transform import to_ndjson, to_raw_records


def test_build_where_covers_one_full_day():
    where = build_where("created_date", date(2026, 10, 13))
    assert where == (
        "created_date >= '2026-10-13T00:00:00' AND created_date < '2026-10-14T00:00:00'"
    )


def test_blob_path_is_date_partitioned():
    assert (
        blob_path("updated", date(2026, 7, 1))
        == "nyc311/raw/service_requests_updated/date=2026-07-01/data.json"
    )


def test_to_raw_records_drops_location_and_adds_metadata():
    rows = [
        {
            "unique_key": "70650491",
            "status": "Open",
            "location": {"type": "Point", "coordinates": [-73.9, 40.8]},
            "latitude": "40.86",
        }
    ]
    recs = to_raw_records(rows, "created", date(2026, 10, 13), "2026-10-14T12:00:00+00:00")
    assert recs == [
        {
            "unique_key": "70650491",
            "status": "Open",
            "latitude": "40.86",
            "_stream": "created",
            "_run_date": "2026-10-13",
            "_loaded_at": "2026-10-14T12:00:00+00:00",
        }
    ]


def test_to_ndjson_one_line_per_record():
    out = to_ndjson([{"a": "1"}, {"a": "2"}])
    assert [json.loads(line) for line in out.splitlines()] == [{"a": "1"}, {"a": "2"}]


def test_schema_has_unique_fields_and_metadata():
    names = [f.name for f in RAW_SCHEMA]
    assert len(names) == len(set(names))
    assert names[: len(RAW_FIELDS)] == RAW_FIELDS
    assert {"_stream", "_run_date", "_loaded_at"} <= set(names)


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class _FakeSession:
    """Serves `total` rows in pages and records the offsets requested."""

    def __init__(self, total):
        self.total = total
        self.offsets = []

    def get(self, url, params, timeout):
        self.offsets.append(params["$offset"])
        start, limit = params["$offset"], params["$limit"]
        n = max(0, min(limit, self.total - start))
        return _FakeResponse([{"unique_key": str(start + i)} for i in range(n)])


def test_fetch_day_paginates_until_short_page():
    session = _FakeSession(total=25)
    rows = fetch_day("created_date", date(2026, 10, 13), page_size=10, session=session)
    assert len(rows) == 25
    assert session.offsets == [0, 10, 20]


def test_fetch_day_handles_exact_multiple_of_page_size():
    session = _FakeSession(total=20)
    rows = fetch_day("created_date", date(2026, 10, 13), page_size=10, session=session)
    assert len(rows) == 20
    assert session.offsets == [0, 10, 20]
