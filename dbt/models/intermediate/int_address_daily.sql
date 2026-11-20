
WITH requests AS (

    SELECT
        created_date AS complaint_date,
        borough,
        complaint_type,
        incident_address,
        latitude,
        longitude

    FROM {{ ref('int_requests_enriched') }}

),

normalized AS (

    SELECT
        complaint_date,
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

    FROM requests

),

classified AS (

    SELECT
        *,

        CASE
            WHEN normalized_address IS NULL THEN FALSE

            -- Queens-style house numbers, e.g. 81-15 250 STREET
            WHEN REGEXP_CONTAINS(
                normalized_address,
                r'^[0-9]+-[0-9]+\s+'
            ) THEN TRUE

            -- Standard house numbers, e.g. 674 MYRTLE AVENUE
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

    FROM normalized

),

location_keys AS (

    SELECT
        complaint_date,
        borough,
        complaint_type,

        CASE
            WHEN has_house_number THEN CONCAT(
                'ADDRESS:',
                borough,
                ':',
                normalized_address
            )

            WHEN latitude BETWEEN 40 AND 41
                 AND longitude BETWEEN -75 AND -73
            THEN CONCAT(
                'COORD:',
                borough,
                ':',
                CAST(ROUND(latitude, 4) AS STRING),
                ',',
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

address_daily AS (

    SELECT
        complaint_date,
        borough,
        complaint_type,
        hotspot_key,
        location_source,
        COUNT(*) AS complaint_count

    FROM location_keys

    WHERE hotspot_key IS NOT NULL

    GROUP BY
        complaint_date,
        borough,
        complaint_type,
        hotspot_key,
        location_source

)

SELECT *
FROM address_daily
