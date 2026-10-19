"""One-off historical load into BigQuery raw tables, without Airflow.

Uses the same helpers as the `nyc311_ingest` DAG and writes to the same GCS
paths and raw table partitions, so the DAG can take over later with no cleanup:
re-running any day just overwrites that day's partition.

Each day is fetched once per stream (the DAG re-pulls a 4-day window per run,
which is wasteful for a large historical range).

Usage (from the repo root, with .env loaded):

    python scripts/load_history.py --start 2026-07-01 --end 2026-10-17
    python scripts/load_history.py --start 2026-10-01 --end 2026-10-03 --dry-run
"""

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from include.nyc311 import config  # noqa: E402
from include.nyc311.api_client import _build_session, fetch_day  # noqa: E402
from include.nyc311.bq_utils import load_partition  # noqa: E402
from include.nyc311.gcs_utils import blob_path, upload_ndjson  # noqa: E402
from include.nyc311.transform import to_ndjson, to_raw_records  # noqa: E402


def day_range(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def load_one(stream: str, run_date: date) -> tuple[str, date, int]:
    session = _build_session(config.NYC311_APP_TOKEN)
    credentials = config.get_credentials()
    rows = fetch_day(config.STREAMS[stream], run_date, session=session)
    loaded_at = datetime.now(timezone.utc).isoformat()
    records = to_raw_records(rows, stream, run_date, loaded_at)
    gcs_uri = upload_ndjson(
        to_ndjson(records),
        bucket_name=config.GCS_BUCKET,
        path=blob_path(stream, run_date),
        project=config.GCP_PROJECT,
        credentials=credentials,
    )
    loaded = load_partition(
        gcs_uri=gcs_uri,
        table_id=config.raw_table_id(stream),
        run_date=run_date,
        project=config.GCP_PROJECT,
        location=config.BQ_LOCATION,
        credentials=credentials,
    )
    return stream, run_date, loaded


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--start", required=True, type=date.fromisoformat)
    parser.add_argument("--end", required=True, type=date.fromisoformat)
    parser.add_argument("--streams", default="created,updated")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.end < args.start:
        parser.error("--end must be on or after --start")
    streams = [s.strip() for s in args.streams.split(",")]
    unknown = set(streams) - set(config.STREAMS)
    if unknown:
        parser.error(f"unknown stream(s): {', '.join(sorted(unknown))}")

    jobs = [(s, d) for d in day_range(args.start, args.end) for s in streams]
    print(f"{len(jobs)} jobs: {args.start} → {args.end}, streams={streams}")
    if args.dry_run:
        for s, d in jobs:
            print(f"  would load {s} {d} -> {config.raw_table_id(s)}")
        return 0
    if not config.NYC311_APP_TOKEN:
        print("WARNING: NYC311_APP_TOKEN is empty; requests will be heavily throttled.")

    failures = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(load_one, s, d): (s, d) for s, d in jobs}
        for i, fut in enumerate(as_completed(futures), 1):
            s, d = futures[fut]
            try:
                _, _, n = fut.result()
                print(f"[{i}/{len(jobs)}] {s:7} {d}: {n:>6} rows")
            except Exception as exc:  # keep going; report at the end
                failures.append((s, d, exc))
                print(f"[{i}/{len(jobs)}] {s:7} {d}: FAILED ({exc})")

    if failures:
        print(f"\n{len(failures)} job(s) failed. Re-run just those days, e.g.:")
        for s, d, _ in sorted(failures, key=lambda f: (f[1], f[0])):
            print(f"  python scripts/load_history.py --start {d} --end {d} --streams {s}")
        return 1
    print("\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
