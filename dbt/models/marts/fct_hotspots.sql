
{{ config(materialized='table') }}

{% set cutoff_date = as_of_date() %}
{% set recent_days = var('hotspot_window_days', 3) %}
{% set chronic_days = var('chronic_window_days', 30) %}
{% set chronic_min_count = var('chronic_min_count', 5) %}
{% set chronic_min_days = var('chronic_min_days', 3) %}

WITH source_data AS (

    SELECT
        complaint_date,
        borough,
        complaint_type,
        hotspot_key,
        location_source,
        complaint_count

    FROM {{ ref('int_address_daily') }}

    WHERE complaint_date BETWEEN
        DATE_SUB(
            {{ cutoff_date }},
            INTERVAL {{ chronic_days - 1 }} DAY
        )
        AND {{ cutoff_date }}

),

hotspot_counts AS (

    SELECT
        borough,
        complaint_type,
        hotspot_key,
        location_source,

        -- Complaints during the last 3 complete calendar days
        SUM(
            CASE
                WHEN complaint_date >= DATE_SUB(
                    {{ cutoff_date }},
                    INTERVAL {{ recent_days - 1 }} DAY
                )
                THEN complaint_count
                ELSE 0
            END
        ) AS complaints_72h,

        -- Number of active days in the recent window
        COUNTIF(
            complaint_date >= DATE_SUB(
                {{ cutoff_date }},
                INTERVAL {{ recent_days - 1 }} DAY
            )
        ) AS active_days_72h,

        -- Complaints during the last 30 days
        SUM(complaint_count) AS complaints_30d,

        -- Number of active days in the last 30 days
        COUNT(*) AS active_days_30d,

        MAX(complaint_date) AS last_complaint_date

    FROM source_data

    GROUP BY
        borough,
        complaint_type,
        hotspot_key,
        location_source

),

active_hotspots AS (

    SELECT
        *,

        -- Chronic hotspot definition
        CASE
            WHEN complaints_30d >= {{ chronic_min_count }}
             AND active_days_30d >= {{ chronic_min_days }}
            THEN TRUE
            ELSE FALSE
        END AS chronic_flag

    FROM hotspot_counts

    -- Keep locations with complaints in the recent window
    WHERE complaints_72h > 0

),

ranked_hotspots AS (

    SELECT
        *,

        DENSE_RANK() OVER (
            PARTITION BY borough, complaint_type
            ORDER BY complaints_72h DESC
        ) AS hotspot_rank

    FROM active_hotspots

)

SELECT
    {{ cutoff_date }} AS reporting_cutoff_date,

    DATE_SUB(
        {{ cutoff_date }},
        INTERVAL {{ recent_days - 1 }} DAY
    ) AS window_start_date,

    {{ cutoff_date }} AS window_end_date,

    borough,
    complaint_type,
    hotspot_key,
    location_source,

    complaints_72h,
    active_days_72h,

    complaints_30d,
    active_days_30d,

    chronic_flag,
    hotspot_rank,
    last_complaint_date

FROM ranked_hotspots
