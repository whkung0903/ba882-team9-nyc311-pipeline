
{% set cutoff = var('alerts_cutoff_date', '2026-11-15') %}
{% set multiplier = var('spike_multiplier', 3) %}
{% set min_count = var('min_alert_count', 5) %}

WITH source_daily AS (
    SELECT
        complaint_date,
        borough,
        complaint_type,
        day_type,
        complaint_count
    FROM {{ ref('int_daily_type_borough') }}
    WHERE complaint_date <= DATE('{{ cutoff }}')
),

history AS (
    SELECT
        *,
        LAG(complaint_count, 1) OVER (
            PARTITION BY borough, complaint_type,
                EXTRACT(DAYOFWEEK FROM complaint_date)
            ORDER BY complaint_date
        ) AS prev_week_1,

        LAG(complaint_count, 2) OVER (
            PARTITION BY borough, complaint_type,
                EXTRACT(DAYOFWEEK FROM complaint_date)
            ORDER BY complaint_date
        ) AS prev_week_2,

        LAG(complaint_count, 3) OVER (
            PARTITION BY borough, complaint_type,
                EXTRACT(DAYOFWEEK FROM complaint_date)
            ORDER BY complaint_date
        ) AS prev_week_3

    FROM source_daily
),

expected AS (
    SELECT
        *,
        CASE
            WHEN prev_week_1 IS NULL
              OR prev_week_2 IS NULL
              OR prev_week_3 IS NULL
            THEN NULL
            ELSE
                prev_week_1 + prev_week_2 + prev_week_3
                - GREATEST(
                    prev_week_1, prev_week_2, prev_week_3
                )
                - LEAST(
                    prev_week_1, prev_week_2, prev_week_3
                )
        END AS expected_median
    FROM history
),

comparison AS (
    SELECT
        COUNTIF(
            a.complaint_date IS NULL
            OR e.complaint_date IS NULL
        ) AS missing_or_extra_rows,

        COUNTIF(
            a.complaint_count IS DISTINCT FROM e.complaint_count
            OR a.day_type IS DISTINCT FROM e.day_type
        ) AS count_mismatches,

        COUNTIF(
            a.prev_week_1 IS DISTINCT FROM e.prev_week_1
            OR a.prev_week_2 IS DISTINCT FROM e.prev_week_2
            OR a.prev_week_3 IS DISTINCT FROM e.prev_week_3
            OR a.historical_median IS DISTINCT FROM e.expected_median
        ) AS baseline_mismatches,

        COUNTIF(
            a.ratio_to_baseline IS DISTINCT FROM
                SAFE_DIVIDE(e.complaint_count, e.expected_median)

            OR a.baseline_status IS DISTINCT FROM
                CASE
                    WHEN e.expected_median IS NULL
                        THEN 'INSUFFICIENT_HISTORY'
                    WHEN e.expected_median = 0
                        THEN 'ZERO_BASELINE'
                    ELSE 'POSITIVE_BASELINE'
                END
        ) AS baseline_status_mismatches,

        COUNTIF(
            a.is_3x_spike IS DISTINCT FROM
                CASE
                    WHEN e.expected_median > 0
                     AND e.complaint_count >= 3 * e.expected_median
                    THEN TRUE
                    ELSE FALSE
                END

            OR a.alert_flag IS DISTINCT FROM
                CASE
                    WHEN e.expected_median IS NULL THEN FALSE
                    WHEN e.complaint_count < {{ min_count }} THEN FALSE
                    WHEN e.expected_median = 0 THEN TRUE
                    WHEN e.complaint_count >=
                         {{ multiplier }} * e.expected_median
                    THEN TRUE
                    ELSE FALSE
                END
        ) AS alert_mismatches,

        COUNTIF(
            a.reporting_cutoff_date IS DISTINCT FROM
                DATE('{{ cutoff }}')
            OR a.is_reporting_date IS DISTINCT FROM
                (a.complaint_date = DATE('{{ cutoff }}'))
        ) AS reporting_date_mismatches

    FROM expected e
    FULL OUTER JOIN {{ ref('fct_daily_alerts') }} a
        ON e.complaint_date = a.complaint_date
       AND e.borough = a.borough
       AND e.complaint_type = a.complaint_type
),

duplicates AS (
    SELECT COUNT(*) AS duplicate_groups
    FROM (
        SELECT complaint_date, borough, complaint_type
        FROM {{ ref('fct_daily_alerts') }}
        GROUP BY 1, 2, 3
        HAVING COUNT(*) > 1
    )
)

SELECT issue, failed_rows
FROM comparison
CROSS JOIN duplicates
CROSS JOIN UNNEST([
    STRUCT('missing_or_extra_rows' AS issue,
           missing_or_extra_rows AS failed_rows),
    STRUCT('count_mismatches', count_mismatches),
    STRUCT('baseline_mismatches', baseline_mismatches),
    STRUCT('baseline_status_mismatches', baseline_status_mismatches),
    STRUCT('alert_mismatches', alert_mismatches),
    STRUCT('reporting_date_mismatches', reporting_date_mismatches),
    STRUCT('duplicate_groups', duplicate_groups)
])
WHERE failed_rows > 0
