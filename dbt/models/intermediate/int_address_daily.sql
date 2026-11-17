
WITH requests AS (

    SELECT
        created_date AS complaint_date,
        borough,
        incident_address

    FROM {{ ref('int_requests_enriched') }}

    WHERE incident_address IS NOT NULL

),

address_daily AS (

    SELECT
        complaint_date,
        borough,
        incident_address,
        COUNT(*) AS complaint_count

    FROM requests

    GROUP BY
        complaint_date,
        borough,
        incident_address

)

SELECT *
FROM address_daily
