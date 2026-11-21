WITH expected AS (
    SELECT {{ as_of_date() }} AS cutoff_date
)

SELECT
    h.hotspot_key,
    h.reporting_cutoff_date,
    h.window_start_date,
    h.window_end_date

FROM {{ ref('fct_hotspots') }} h
CROSS JOIN expected e

WHERE h.reporting_cutoff_date IS DISTINCT FROM e.cutoff_date
   OR h.window_start_date IS DISTINCT FROM
       DATE_SUB(
           e.cutoff_date,
           INTERVAL {{ var('hotspot_window_days', 3) - 1 }} DAY
       )
   OR h.window_end_date IS DISTINCT FROM e.cutoff_date
