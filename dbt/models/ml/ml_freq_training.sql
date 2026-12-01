-- Training data for the frequency model: daily request counts per
-- borough x complaint type, from history_start_date to the as-of date.
-- Only series busy enough to model (avg >= ml_min_avg_daily a day); for very
-- quiet series a "spike" is 0 -> 2 requests, which is noise, not a warning.
-- UNSPECIFIED borough is left out (no area to act on).

{% set cutoff = as_of_date() %}

with daily as (

    select
        complaint_date,
        borough,
        complaint_type,
        complaint_count
    from {{ ref('int_daily_type_borough') }}
    where complaint_date >= '{{ var("history_start_date") }}'
      and complaint_date <= {{ cutoff }}
      and borough != 'UNSPECIFIED'

),

busy_series as (

    select borough, complaint_type
    from daily
    group by borough, complaint_type
    having avg(complaint_count) >= {{ var('ml_min_avg_daily') }}

)

select
    concat(d.borough, ' | ', d.complaint_type) as series_id,
    d.borough,
    d.complaint_type,
    d.complaint_date,
    d.complaint_count
from daily d
inner join busy_series s
    on d.borough = s.borough
   and d.complaint_type = s.complaint_type
