
{% set cutoff = var('alerts_cutoff_date', '2026-11-15') %}
{% set recent_days = var('hotspot_window_days', 3) %}
{% set chronic_days = var('chronic_window_days', 30) %}
{% set chronic_min_count = var('chronic_min_count', 5) %}
{% set chronic_min_days = var('chronic_min_days', 3) %}

WITH source_data AS (
    SELECT *
    FROM {{ ref('int_address_daily') }}
    WHERE complaint_date BETWEEN
        DATE_SUB(
            DATE('{{ cutoff }}'),
            INTERVAL {{ chronic_days - 1 }} DAY
        )
        AND DATE('{{ cutoff }}')
),

expected_counts AS (
    SELECT
        borough,
        complaint_type,
        hotspot_key,
        location_source,

        SUM(
            IF(
                complaint_date >= DATE_SUB(
                    DATE('{{ cutoff }}'),
                    INTERVAL {{ recent_days - 1 }} DAY
                ),
                complaint_count,
                0
            )
        ) AS complaints_72h,

        COUNTIF(
            complaint_date >= DATE_SUB(
                DATE('{{ cutoff }}'),
                INTERVAL {{ recent_days - 1 }} DAY
            )
        ) AS active_days_72h,

        SUM(complaint_count) AS complaints_30d,
        COUNT(*) AS active_days_30d,
        MAX(complaint_date) AS last_complaint_date

    FROM source_data
    GROUP BY 1, 2, 3, 4
),

expected AS (
    SELECT
        *,
        complaints_30d >= {{ chronic_min_count }}
        AND active_days_30d >= {{ chronic_min_days }}
            AS chronic_flag,

        DENSE_RANK() OVER (
            PARTITION BY borough, complaint_type
            ORDER BY complaints_72h DESC
        ) AS hotspot_rank

    FROM expected_counts
    WHERE complaints_72h > 0
),

actual AS (
    SELECT
        borough,
        complaint_type,
        hotspot_key,
        location_source,
        complaints_72h,
        active_days_72h,
        complaints_30d,
        active_days_30d,
        last_complaint_date,
        chronic_flag,
        hotspot_rank
    FROM {{ ref('fct_hotspots') }}
),


expected_minus_actual AS (

    SELECT * FROM expected
    EXCEPT DISTINCT
    SELECT * FROM actual

),

actual_minus_expected AS (

    SELECT * FROM actual
    EXCEPT DISTINCT
    SELECT * FROM expected

)

SELECT
    'MISSING_IN_MART' AS issue,
    *
FROM expected_minus_actual

UNION ALL

SELECT
    'EXTRA_IN_MART' AS issue,
    *
FROM actual_minus_expected
