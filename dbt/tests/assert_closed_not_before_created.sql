-- A request should not close before it was created.
-- Configured as a warning: source data may contain a few bad timestamps,
-- and EDA should decide how marts treat them.
{{ config(severity='warn') }}

select request_id, created_at, closed_at
from {{ ref('stg_nyc311__service_requests') }}
where closed_at < created_at
