
WITH requests AS (

    SELECT
        DATE(created_at) AS complaint_date,
        borough,
        complaint_type,
        day_type

    FROM {{ ref('int_requests_enriched') }}

),

daily_counts AS (

    SELECT
        complaint_date,
        borough,
        complaint_type,
        day_type,
        COUNT(*) AS complaint_count

    FROM requests

    GROUP BY
        complaint_date,
        borough,
        complaint_type,
        day_type

)

SELECT *
FROM daily_counts
