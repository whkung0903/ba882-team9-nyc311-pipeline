# EDA guide: exploring NYC 311 in BigQuery

Project `ba882-team9-fall26`. Everyone on the team is a project Owner, so you can
query from the [BigQuery console](https://console.cloud.google.com/bigquery?project=ba882-team9-fall26)
directly. Queries on this data cost almost nothing, but avoid `select *` on the raw
tables without a `where _run_date ...` filter.

## Which table to query

| Table | What it is | Use it for |
|---|---|---|
| `nyc311_staging.stg_nyc311__service_requests` | **One row per request**, latest known state, typed columns (`created_at`, `closed_at` are DATETIME) | **Start here.** Almost all EDA. |
| `nyc311_raw.service_requests_created` | Requests created on `_run_date`, all columns STRING | Checking raw values |
| `nyc311_raw.service_requests_updated` | Requests whose `resolution_action_updated_date` is on `_run_date`, all STRING | See caveat 2 |

Coverage: requests **created 2026-07-01 onward**.

## Caveats before you draw conclusions

1. **The last 1–2 days are incomplete.** NYC Open Data publishes a day's records
   over about two days. A drop on the most recent days is almost certainly not real.
2. **The `updated` table is not an activity log for past days.** When we loaded history,
   each request only appeared on its *latest* update date. A request updated on 7/3
   and again on 9/10 shows up only under 9/10. Going forward, daily loads will capture
   updates as they happen, so this only affects the historical load.
3. **The two raw tables overlap.** A request opened and closed on the same day is in both.
   The staging view already deduplicates; if you query raw, deduplicate on `unique_key`.
4. **Timestamps are NYC local time** as published (no time zone).
5. **Requests created before 7/1** can appear in the `updated` table (old cases closed
   recently). In staging they show `created_at < 2026-07-01`; filter them out for volume
   analysis, but they are useful for resolution-time questions.

## Starter queries

**Daily volume (and the incomplete tail)**
```sql
select date(created_at) as day, count(*) as requests
from `ba882-team9-fall26.nyc311_staging.stg_nyc311__service_requests`
where created_at >= '2026-07-01'
group by 1 order by 1;
```

**Top complaint types**
```sql
select complaint_type, count(*) as n,
       round(100 * count(*) / sum(count(*)) over (), 1) as pct
from `ba882-team9-fall26.nyc311_staging.stg_nyc311__service_requests`
where created_at >= '2026-07-01'
group by 1 order by n desc limit 25;
```

**Time to close by agency**
```sql
select agency,
       count(*) as closed_requests,
       approx_quantiles(datetime_diff(closed_at, created_at, hour), 100)[offset(50)] as median_hours,
       approx_quantiles(datetime_diff(closed_at, created_at, hour), 100)[offset(90)] as p90_hours
from `ba882-team9-fall26.nyc311_staging.stg_nyc311__service_requests`
where created_at >= '2026-07-01' and closed_at is not null
group by 1 order by closed_requests desc;
```

**Status values and missingness**
```sql
select status, count(*) as n,
       countif(closed_at is null) as no_closed_at,
       countif(borough is null or borough = 'UNSPECIFIED') as no_borough,
       countif(latitude is null) as no_coords
from `ba882-team9-fall26.nyc311_staging.stg_nyc311__service_requests`
group by 1 order by n desc;
```

**Borough × weekday pattern**
```sql
select borough, format_date('%a', date(created_at)) as weekday, count(*) as n
from `ba882-team9-fall26.nyc311_staging.stg_nyc311__service_requests`
where created_at >= '2026-07-01'
group by 1, 2 order by 1, 2;
```

## Questions to bring to class

Dashboard
- Which 3–5 metrics would a 311 controller look at every morning?
- Which complaint types are large or volatile enough to monitor on their own?
- What does "anomaly" mean for us: a spike in volume, slow closures, or both? At what grain
  (city, borough, zip; complaint type; agency)?

Data quality
- Which columns are too sparse to use? Are there closed-before-created or far-future dates?
- Are `complaint_type` / `descriptor` values clean, or do they need a mapping seed?
- Which `status` values count as "closed"?

Modeling (dbt layers)
- What belongs in **staging** beyond what's there (renames, casts, value cleanup)?
- What **intermediate** logic do several marts share (e.g. resolution time, closure flags)?
- Which **marts** does the dashboard need: a request-level fact, a daily summary, dimensions
  (agency, complaint type, location, date)? See `docs/erd.md` for the draft.
- Do we need other datasets to join in (e.g. weather, holidays, population by zip)?

Bring one chart or table that surprised you.
