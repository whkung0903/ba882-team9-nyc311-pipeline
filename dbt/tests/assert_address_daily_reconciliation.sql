
WITH source_data AS (
    SELECT
        created_date AS complaint_date,
        borough,
        complaint_type,
        latitude,
        longitude,
        NULLIF(
            REGEXP_REPLACE(
                UPPER(TRIM(incident_address)),
                r'\s+',
                ' '
            ),
            ''
        ) AS normalized_address
    FROM {{ ref('int_requests_enriched') }}
),

classified AS (
    SELECT
        *,
        CASE
            WHEN normalized_address IS NULL THEN FALSE
            WHEN REGEXP_CONTAINS(
                normalized_address,
                r'^[0-9]+-[0-9]+\s+'
            ) THEN TRUE
            WHEN REGEXP_CONTAINS(
                normalized_address,
                r'^[0-9]+\s+'
            )
            AND NOT REGEXP_CONTAINS(
                normalized_address,
                r'^[0-9]+\s+(STREET|ST|AVENUE|AVE|ROAD|RD|BOULEVARD|BLVD|PLACE|PL|DRIVE|DR|LANE|LN)$'
            ) THEN TRUE
            ELSE FALSE
        END AS has_house_number
    FROM source_data
),

expected_keys AS (
    SELECT
        complaint_date,
        borough,
        complaint_type,
        CASE
            WHEN has_house_number THEN CONCAT(
                'ADDRESS:', borough, ':', normalized_address
            )
            WHEN latitude BETWEEN 40 AND 41
             AND longitude BETWEEN -75 AND -73
            THEN CONCAT(
                'COORD:', borough, ':',
                CAST(ROUND(latitude, 4) AS STRING), ',',
                CAST(ROUND(longitude, 4) AS STRING)
            )
            ELSE NULL
        END AS hotspot_key,
        CASE
            WHEN has_house_number THEN 'ADDRESS'
            WHEN latitude BETWEEN 40 AND 41
             AND longitude BETWEEN -75 AND -73
            THEN 'COORD'
            ELSE 'UNLOCATED'
        END AS location_source
    FROM classified
),

expected AS (
    SELECT
        complaint_date,
        borough,
        complaint_type,
        hotspot_key,
        location_source,
        COUNT(*) AS complaint_count
    FROM expected_keys
    WHERE hotspot_key IS NOT NULL
    GROUP BY 1, 2, 3, 4, 5
),

actual AS (
    SELECT
        complaint_date,
        borough,
        complaint_type,
        hotspot_key,
        location_source,
        complaint_count
    FROM {{ ref('int_address_daily') }}
),

differences AS (
    SELECT
        'MISSING_OR_DIFFERENT' AS issue,
        *
    FROM (
        SELECT * FROM expected
        EXCEPT DISTINCT
        SELECT * FROM actual
    )

    UNION ALL

    SELECT
        'EXTRA_OR_DIFFERENT' AS issue,
        *
    FROM (
        SELECT * FROM actual
        EXCEPT DISTINCT
        SELECT * FROM expected
    )
)

SELECT *
FROM differences
