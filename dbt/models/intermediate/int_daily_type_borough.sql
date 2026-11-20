
WITH requests AS (

    SELECT
        created_date AS complaint_date,
        COALESCE(
            NULLIF(UPPER(TRIM(borough)), ''),
            'UNSPECIFIED'
        ) AS borough,
        COALESCE(
            NULLIF(TRIM(complaint_type), ''),
            'UNKNOWN'
        ) AS complaint_type

    FROM {{ ref('int_requests_enriched') }}

    WHERE created_date IS NOT NULL

),

date_limits AS (

    SELECT
        MIN(complaint_date) AS first_date,
        MAX(complaint_date) AS last_date

    FROM requests

),

dates AS (

    SELECT
        d.date AS complaint_date,
        d.day_of_week,
        d.day_type,
        d.is_holiday

    FROM {{ ref('seed_day_types') }} d

    CROSS JOIN date_limits l

    WHERE d.date BETWEEN l.first_date AND l.last_date

),

borough_types AS (

    SELECT DISTINCT
        borough,
        complaint_type

    FROM requests

),

daily_counts AS (

    SELECT
        complaint_date,
        borough,
        complaint_type,
        COUNT(*) AS complaint_count

    FROM requests

    GROUP BY
        complaint_date,
        borough,
        complaint_type

),

zero_filled AS (

    SELECT
        d.complaint_date,
        b.borough,
        b.complaint_type,
        d.day_of_week,
        d.day_type,
        d.is_holiday,

        COALESCE(
            c.complaint_count,
            0
        ) AS complaint_count

    FROM dates d

    CROSS JOIN borough_types b

    LEFT JOIN daily_counts c
        ON d.complaint_date = c.complaint_date
        AND b.borough = c.borough
        AND b.complaint_type = c.complaint_type

)

SELECT *
FROM zero_filled


