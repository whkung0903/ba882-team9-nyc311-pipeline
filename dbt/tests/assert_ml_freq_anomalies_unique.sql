-- ml_freq_anomalies has one row per series per day.
select series_id, complaint_date, count(*) as n
from {{ ref('ml_freq_anomalies') }}
group by series_id, complaint_date
having count(*) > 1
