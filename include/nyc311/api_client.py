"""Client for the NYC 311 Service Requests dataset (Socrata SODA 2.1).

Dataset: https://data.cityofnewyork.us/d/erm2-nwe9
"""

from datetime import date, timedelta

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE_URL = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"

# SODA 2.1 allows up to 50,000 rows per request. A normal day is
# ~11k created + ~16k updated rows, so one page usually suffices,
# but we always paginate in case of spikes.
PAGE_SIZE = 50_000


def _build_session(app_token: str | None) -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=5,
        backoff_factor=2,  # 2s, 4s, 8s, ...
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    if app_token:
        session.headers["X-App-Token"] = app_token
    return session


def build_where(field: str, target_date: date) -> str:
    """SoQL filter for one full calendar day on `field`.

    The dataset's timestamps are floating (NYC local time, no offset),
    so a day is [YYYY-MM-DDT00:00:00, next day T00:00:00).
    """
    start = f"{target_date.isoformat()}T00:00:00"
    end = f"{(target_date + timedelta(days=1)).isoformat()}T00:00:00"
    return f"{field} >= '{start}' AND {field} < '{end}'"


def fetch_day(
    field: str,
    target_date: date,
    app_token: str | None = None,
    page_size: int = PAGE_SIZE,
    timeout: int = 120,
    session: requests.Session | None = None,
) -> list[dict]:
    """Fetch every row whose `field` falls on `target_date`."""
    session = session or _build_session(app_token)
    where = build_where(field, target_date)

    rows: list[dict] = []
    offset = 0
    while True:
        params = {
            "$where": where,
            "$order": ":id",  # stable system ordering for paging
            "$limit": page_size,
            "$offset": offset,
        }
        resp = session.get(BASE_URL, params=params, timeout=timeout)
        resp.raise_for_status()
        page = resp.json()
        rows.extend(page)
        if len(page) < page_size:
            break
        offset += page_size
    return rows
