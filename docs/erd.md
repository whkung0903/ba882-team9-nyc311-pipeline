# Data model (draft)

> **Status: draft for discussion.** Raw and staging exist. Intermediate and
> mart models below are a proposal for the Layers task (11/10) to confirm
> against the dashboard and ML requirements.

## Layers

| Layer | Dataset | Objects | Built by |
|---|---|---|---|
| Raw | `nyc311_raw` | `service_requests_created`, `service_requests_updated` (append, partitioned by `_run_date`) | Airflow |
| Staging | `nyc311_staging` | `stg_nyc311__service_requests` (latest state per request) | dbt |
| Intermediate | `nyc311_intermediate` | e.g. `int_request_status_history` | dbt |
| Marts | `nyc311_marts` | star schema below + daily summary | dbt |

Course requirement check: at least 5 warehouse tables, at least 3 of them
updated by each pipeline run. The two raw tables, `fct_service_requests`,
`fct_request_status_history` and `fct_daily_request_summary` all change daily.

## Proposed star schema

```mermaid
erDiagram
    FCT_SERVICE_REQUESTS {
        string request_id PK
        date created_date FK
        string agency_id FK
        string complaint_type_id FK
        string location_id FK
        datetime created_at
        datetime closed_at
        string status
        float hours_to_close
        boolean is_closed
    }
    FCT_REQUEST_STATUS_HISTORY {
        string request_id FK
        date run_date
        string status
        datetime resolution_updated_at
    }
    FCT_DAILY_REQUEST_SUMMARY {
        date summary_date FK
        string agency_id FK
        string complaint_type_id FK
        string borough
        int requests_opened
        int requests_closed
        float median_hours_to_close
    }
    DIM_AGENCY {
        string agency_id PK
        string agency_name
    }
    DIM_COMPLAINT_TYPE {
        string complaint_type_id PK
        string complaint_type
        string descriptor
    }
    DIM_LOCATION {
        string location_id PK
        string borough
        string incident_zip
        string community_board
        string council_district
        string police_precinct
    }
    DIM_DATE {
        date date_day PK
        int day_of_week
        boolean is_weekend
        boolean is_holiday
        int month
    }

    DIM_AGENCY ||--o{ FCT_SERVICE_REQUESTS : handles
    DIM_COMPLAINT_TYPE ||--o{ FCT_SERVICE_REQUESTS : classifies
    DIM_LOCATION ||--o{ FCT_SERVICE_REQUESTS : located_in
    DIM_DATE ||--o{ FCT_SERVICE_REQUESTS : created_on
    FCT_SERVICE_REQUESTS ||--o{ FCT_REQUEST_STATUS_HISTORY : has
    DIM_DATE ||--o{ FCT_DAILY_REQUEST_SUMMARY : summarizes
```

## Open questions for EDA

- How complete is a day's data the morning after? (Re-count a day 1, 2 and
  7 days later to choose `NYC311_LAG_DAYS`.)
- Of the ~16k daily "updated" rows, how old are the underlying requests?
  Large batches of very old requests may be system updates, not real work.
- Which `status` values exist, and which count as "closed"?
