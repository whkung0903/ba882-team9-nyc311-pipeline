
{% set cutoff = var('alerts_cutoff_date', '2026-11-15') %}

WITH address_counts AS (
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
      AND complaint_date <= DATE('{{ cutoff }}')

    GROUP BY 1, 2, 3, 4
),

expected_top AS (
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
    a.complaint_date,
    a.borough,
    a.complaint_type,
    a.top_address,
    e.top_address AS expected_top_address,
    a.top_address_count,
    e.top_address_count AS expected_count

FROM {{ ref('fct_daily_alerts') }} a

FULL OUTER JOIN expected_top e
    ON a.complaint_date = e.complaint_date
   AND a.borough = e.borough
   AND a.complaint_type = e.complaint_type

WHERE a.complaint_date IS NULL
   OR a.top_address IS DISTINCT FROM e.top_address
   OR a.top_address_count IS DISTINCT FROM e.top_address_count
