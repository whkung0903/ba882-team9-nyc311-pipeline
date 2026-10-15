"""The "small t" in EtLT: light hygiene before data lands in the warehouse.

No business logic here — no joins, aggregations or derived metrics.
Those belong in dbt.
"""

import json
from datetime import date

# Dropped because latitude/longitude already carry the same information.
DROP_FIELDS = {"location"}


def to_raw_records(
    rows: list[dict], stream: str, run_date: date, loaded_at: str
) -> list[dict]:
    """Flatten API rows into string-valued records plus load metadata."""
    records = []
    for row in rows:
        rec = {}
        for key, value in row.items():
            if key in DROP_FIELDS or key.startswith(":"):
                continue
            if value is None:
                rec[key] = None
            elif isinstance(value, (dict, list)):
                rec[key] = json.dumps(value)
            else:
                rec[key] = str(value)
        rec["_stream"] = stream
        rec["_run_date"] = run_date.isoformat()
        rec["_loaded_at"] = loaded_at
        records.append(rec)
    return records


def to_ndjson(records: list[dict]) -> str:
    """Newline-delimited JSON, the format BigQuery load jobs expect."""
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in records)
