
WITH daily AS (
    SELECT *
    FROM {{ ref('int_daily_type_borough') }}
),

duplicate_groups AS (
    SELECT
        complaint_date,
        borough,
        complaint_type
    FROM daily
    GROUP BY 1, 2, 3
    HAVING COUNT(*) > 1
),

checks AS (
    SELECT
        (SELECT COUNT(*) FROM duplicate_groups)
            AS duplicate_groups,

        (SELECT COUNTIF(complaint_count < 0) FROM daily)
            AS negative_count_rows,

        (SELECT SUM(complaint_count) FROM daily)
            AS aggregated_complaints,

        (SELECT COUNT(*) FROM {{ ref('int_requests_enriched') }})
            AS original_complaints
)

SELECT *
FROM checks

WHERE duplicate_groups > 0
   OR negative_count_rows > 0
   OR aggregated_complaints IS NULL
   OR aggregated_complaints != original_complaints
