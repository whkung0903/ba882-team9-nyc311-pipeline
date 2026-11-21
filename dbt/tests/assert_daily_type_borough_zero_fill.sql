
WITH date_bounds AS (

    SELECT
        MIN(created_date) AS first_date,
        MAX(created_date) AS last_date
    FROM {{ ref('int_requests_enriched') }}
    WHERE created_date IS NOT NULL

),

calendar AS (

    SELECT
        d.date AS complaint_date
    FROM {{ ref('seed_day_types') }} d
    CROSS JOIN date_bounds b
    WHERE d.date BETWEEN b.first_date AND b.last_date

),

combinations AS (

    SELECT DISTINCT
        borough,
        complaint_type
    FROM {{ ref('int_daily_type_borough') }}

),

expected_grid AS (

    SELECT
        c.complaint_date,
        x.borough,
        x.complaint_type
    FROM calendar c
    CROSS JOIN combinations x

),

actual AS (

    SELECT
        complaint_date,
        borough,
        complaint_type
    FROM {{ ref('int_daily_type_borough') }}

)

SELECT
    e.complaint_date,
    e.borough,
    e.complaint_type

FROM expected_grid e

LEFT JOIN actual a
    ON e.complaint_date = a.complaint_date
   AND e.borough = a.borough
   AND e.complaint_type = a.complaint_type

WHERE a.complaint_date IS NULL
