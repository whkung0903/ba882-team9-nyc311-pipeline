
{% set cutoff = var('alerts_cutoff_date', '2026-11-15') %}

WITH requests AS (
    SELECT
        created_date,
        created_at,
        closed_at,
        is_closed,
        is_no_violation,
        COALESCE(
            NULLIF(UPPER(TRIM(agency)), ''),
            'UNSPECIFIED'
        ) AS agency
    FROM {{ ref('int_requests_enriched') }}
    WHERE created_date IS NOT NULL
      AND created_date <= DATE('{{ cutoff }}')
),

events AS (
    SELECT
        created_date AS activity_date,
        agency,
        COUNT(*) AS created_count,
        0 AS closed_count,
        0 AS no_violation_count
    FROM requests
    GROUP BY 1, 2

    UNION ALL

    SELECT
        DATE(closed_at) AS activity_date,
        agency,
        0 AS created_count,
        COUNT(*) AS closed_count,
        COUNTIF(is_no_violation = TRUE)
            AS no_violation_count
    FROM requests
    WHERE is_closed = TRUE
      AND closed_at IS NOT NULL
      AND created_at IS NOT NULL
      AND closed_at >= created_at
      AND DATE(closed_at) <= DATE('{{ cutoff }}')
    GROUP BY 1, 2
),

daily_events AS (
    SELECT
        activity_date,
        agency,
        SUM(created_count) AS created_count,
        SUM(closed_count) AS closed_count,
        SUM(no_violation_count) AS no_violation_count
    FROM events
    GROUP BY 1, 2
),

calendar AS (
    SELECT
        date AS activity_date,
        day_type
    FROM {{ ref('seed_day_types') }}
    WHERE date BETWEEN
        (SELECT MIN(created_date) FROM requests)
        AND DATE('{{ cutoff }}')
),

agencies AS (
    SELECT DISTINCT agency
    FROM requests
),

expected_daily AS (
    SELECT
        c.activity_date,
        c.day_type,
        a.agency,
        COALESCE(e.created_count, 0) AS created_count,
        COALESCE(e.closed_count, 0) AS closed_count,
        COALESCE(e.no_violation_count, 0)
            AS no_violation_count
    FROM calendar c
    CROSS JOIN agencies a
    LEFT JOIN daily_events e
        ON c.activity_date = e.activity_date
       AND a.agency = e.agency
),

expected_flow AS (
    SELECT
        *,
        created_count - closed_count AS net_flow,
        SUM(created_count - closed_count) OVER (
            PARTITION BY agency
            ORDER BY activity_date
            ROWS BETWEEN UNBOUNDED PRECEDING
            AND CURRENT ROW
        ) AS cumulative_backlog,
        SAFE_DIVIDE(
            no_violation_count,
            closed_count
        ) AS no_violation_rate
    FROM expected_daily
),

expected AS (
    SELECT
        *,
        DATE('{{ cutoff }}') AS reporting_cutoff_date,
        activity_date = DATE('{{ cutoff }}')
            AS is_reporting_date
    FROM expected_flow
),

actual AS (
    SELECT *
    FROM {{ ref('fct_agency_daily_flow') }}
),

mismatches AS (
    SELECT
        COALESCE(e.activity_date, a.activity_date)
            AS activity_date,
        COALESCE(e.agency, a.agency) AS agency
    FROM expected e
    FULL OUTER JOIN actual a
        ON e.activity_date = a.activity_date
       AND e.agency = a.agency
    WHERE e.activity_date IS NULL
       OR a.activity_date IS NULL
       OR e.day_type IS DISTINCT FROM a.day_type
       OR e.created_count IS DISTINCT FROM a.created_count
       OR e.closed_count IS DISTINCT FROM a.closed_count
       OR e.no_violation_count IS DISTINCT FROM a.no_violation_count
       OR e.net_flow IS DISTINCT FROM a.net_flow
       OR e.cumulative_backlog IS DISTINCT FROM a.cumulative_backlog
       OR e.no_violation_rate IS DISTINCT FROM a.no_violation_rate
       OR e.reporting_cutoff_date IS DISTINCT FROM a.reporting_cutoff_date
       OR e.is_reporting_date IS DISTINCT FROM a.is_reporting_date
),

duplicates AS (
    SELECT activity_date, agency
    FROM actual
    GROUP BY 1, 2
    HAVING COUNT(*) > 1
)

SELECT
    'VALUE_OR_COVERAGE_MISMATCH' AS issue,
    activity_date,
    agency
FROM mismatches

UNION ALL

SELECT
    'DUPLICATE_AGENCY_DATE' AS issue,
    activity_date,
    agency
FROM duplicates
