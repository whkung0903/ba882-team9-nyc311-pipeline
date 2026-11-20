
{% set cutoff_date = var('alerts_cutoff_date', '2026-11-15') %}
{% set multiplier = var('spike_multiplier', 3) %}
{% set min_count = var('min_alert_count', 5) %}

WITH daily AS (

    SELECT
        complaint_date,
        borough,
        complaint_type,
        day_type,
        complaint_count

    FROM {{ ref('int_daily_type_borough') }}

    WHERE complaint_date <= DATE('{{ cutoff_date }}')

),

historical AS (

    SELECT
        *,

        LAG(complaint_count, 1) OVER (
            PARTITION BY
                borough,
                complaint_type,
                EXTRACT(DAYOFWEEK FROM complaint_date)
            ORDER BY complaint_date
        ) AS prev_week_1,

        LAG(complaint_count, 2) OVER (
            PARTITION BY
                borough,
                complaint_type,
                EXTRACT(DAYOFWEEK FROM complaint_date)
            ORDER BY complaint_date
        ) AS prev_week_2,

        LAG(complaint_count, 3) OVER (
            PARTITION BY
                borough,
                complaint_type,
                EXTRACT(DAYOFWEEK FROM complaint_date)
            ORDER BY complaint_date
        ) AS prev_week_3

    FROM daily

),

baselines AS (

    SELECT
        *,

        CASE
            WHEN prev_week_1 IS NOT NULL
             AND prev_week_2 IS NOT NULL
             AND prev_week_3 IS NOT NULL

            THEN
                prev_week_1 + prev_week_2 + prev_week_3
                - GREATEST(
                    prev_week_1,
                    prev_week_2,
                    prev_week_3
                )
                - LEAST(
                    prev_week_1,
                    prev_week_2,
                    prev_week_3
                )

            ELSE NULL
        END AS historical_median

    FROM historical

),

address_counts AS (

    SELECT
        complaint_date,

        COALESCE(
            NULLIF(UPPER(TRIM(borough)), ''),
            'UNSPECIFIED'
        ) AS borough,

        COALESCE(
            NULLIF(TRIM(complaint_type), ''),
            'UNKNOWN'
        ) AS complaint_type,

        hotspot_key,
        SUM(complaint_count) AS address_count

    FROM {{ ref('int_address_daily') }}

    WHERE location_source = 'ADDRESS'
      AND complaint_date <= DATE('{{ cutoff_date }}')

    GROUP BY 1, 2, 3, 4

),

top_addresses AS (

    SELECT
        complaint_date,
        borough,
        complaint_type,

        REGEXP_REPLACE(
            hotspot_key,
            r'^ADDRESS:[^:]+:',
            ''
        ) AS top_address,

        address_count AS top_address_count

    FROM address_counts

    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY
            complaint_date,
            borough,
            complaint_type
        ORDER BY
            address_count DESC,
            hotspot_key
    ) = 1

)

SELECT
    b.complaint_date,
    b.borough,
    b.complaint_type,
    b.day_type,
    b.complaint_count,

    b.prev_week_1,
    b.prev_week_2,
    b.prev_week_3,
    b.historical_median,

    SAFE_DIVIDE(
        b.complaint_count,
        b.historical_median
    ) AS ratio_to_baseline,

    CASE
        WHEN b.historical_median IS NULL
            THEN 'INSUFFICIENT_HISTORY'
        WHEN b.historical_median = 0
            THEN 'ZERO_BASELINE'
        ELSE 'POSITIVE_BASELINE'
    END AS baseline_status,

    CASE
        WHEN b.historical_median > 0
         AND b.complaint_count >=
             3 * b.historical_median
        THEN TRUE
        ELSE FALSE
    END AS is_3x_spike,

    CASE
        WHEN b.historical_median IS NULL
            THEN FALSE
        WHEN b.complaint_count < {{ min_count }}
            THEN FALSE
        WHEN b.historical_median = 0
            THEN TRUE
        WHEN b.complaint_count >=
             {{ multiplier }} * b.historical_median
            THEN TRUE
        ELSE FALSE
    END AS alert_flag,

    a.top_address,
    a.top_address_count,

    DATE('{{ cutoff_date }}') AS reporting_cutoff_date,

    b.complaint_date = DATE('{{ cutoff_date }}')
        AS is_reporting_date

FROM baselines b

LEFT JOIN top_addresses a
    ON b.complaint_date = a.complaint_date
   AND b.borough = a.borough
   AND b.complaint_type = a.complaint_type

