
WITH daily AS (

    SELECT *
    FROM {{ ref('int_address_daily') }}

),

duplicate_groups AS (

    SELECT
        complaint_date,
        borough,
        complaint_type,
        hotspot_key

    FROM daily

    GROUP BY 1, 2, 3, 4
    HAVING COUNT(*) > 1

),

checks AS (

    SELECT
        (SELECT COUNT(*) FROM duplicate_groups)
            AS duplicate_groups,

        (SELECT COUNTIF(complaint_count <= 0)
         FROM daily)
            AS invalid_count_rows,

        (SELECT COUNTIF(
            TRIM(hotspot_key) = ''
         ) FROM daily)
            AS empty_hotspot_keys

)

SELECT *
FROM checks

WHERE duplicate_groups > 0
   OR invalid_count_rows > 0
   OR empty_hotspot_keys > 0
