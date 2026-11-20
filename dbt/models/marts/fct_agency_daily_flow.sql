
{{ config(materialized='table') }}

{% set cutoff_date = var('alerts_cutoff_date', '2026-11-15') %}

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
      AND created_date <= DATE('{{ cutoff_date }}')

),

date_bounds AS (

    SELECT
        MIN(created_date) AS first_date
    FROM requests

),

calendar AS (

    SELECT
        d.date AS activity_date,
        d.day_type

    FROM {{ ref('seed_day_types') }} d
    CROSS JOIN date_bounds b

    WHERE d.date BETWEEN b.first_date
                     AND DATE('{{ cutoff_date }}')

),

agencies AS (

    SELECT DISTINCT agency
    FROM requests

),

daily_grid AS (

    SELECT
        c.activity_date,
        c.day_type,
        a.agency

    FROM calendar c
    CROSS JOIN agencies a

),

daily_created AS (

    SELECT
        created_date AS activity_date,
        agency,
        COUNT(*) AS created_count

    FROM requests

    GROUP BY 1, 2

),

daily_closed AS (

    SELECT
        DATE(closed_at) AS activity_date,
        agency,

        COUNT(*) AS closed_count,

        COUNTIF(
            is_no_violation = TRUE
        ) AS no_violation_count

    FROM requests

    WHERE is_closed = TRUE
      AND closed_at IS NOT NULL
      AND created_at IS NOT NULL
      AND closed_at >= created_at
      AND DATE(closed_at) <= DATE('{{ cutoff_date }}')

    GROUP BY 1, 2

),

daily_flow AS (

    SELECT
        g.activity_date,
        g.day_type,
        g.agency,

        COALESCE(
            c.created_count, 0
        ) AS created_count,

        COALESCE(
            cl.closed_count, 0
        ) AS closed_count,

        COALESCE(
            cl.no_violation_count, 0
        ) AS no_violation_count

    FROM daily_grid g

    LEFT JOIN daily_created c
        ON g.activity_date = c.activity_date
       AND g.agency = c.agency

    LEFT JOIN daily_closed cl
        ON g.activity_date = cl.activity_date
       AND g.agency = cl.agency

),

backlog_flow AS (

    SELECT
        *,

        created_count - closed_count AS net_flow,

        SUM(
            created_count - closed_count
        ) OVER (
            PARTITION BY agency
            ORDER BY activity_date
            ROWS BETWEEN UNBOUNDED PRECEDING
                     AND CURRENT ROW
        ) AS cumulative_backlog

    FROM daily_flow

)

SELECT
    activity_date,
    day_type,
    agency,

    created_count,
    closed_count,
    net_flow,
    cumulative_backlog,

    no_violation_count,

    SAFE_DIVIDE(
        no_violation_count,
        closed_count
    ) AS no_violation_rate,

    DATE('{{ cutoff_date }}')
        AS reporting_cutoff_date,

    activity_date = DATE('{{ cutoff_date }}')
        AS is_reporting_date

FROM backlog_flow
