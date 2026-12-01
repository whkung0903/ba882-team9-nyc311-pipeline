-- Fair closing-time test: fresh boosted tree, random forest and linear
-- regression, trained only on months BEFORE a test month (ml_fair_test_rows),
-- scored on that month's requests, which have had 1-2 months to close.
-- The simple guess (typical time per complaint type) uses the training rows only.
--   within_2x    = share predicted within 2x of the real time (higher is better)
--   typical_miss = typical error as a factor (lower is better)
-- Built only with --vars '{ml_compare_models: true}'.

{{ config(
    enabled=var('ml_compare_models', false),
    pre_hook=[
        "{{ train_fair_test_model('BOOSTED_TREE_REGRESSOR', 'fair_test_boosted_model') }}",
        "{{ train_fair_test_model('LINEAR_REG', 'fair_test_linear_model') }}",
        "{{ train_fair_test_model('RANDOM_FOREST_REGRESSOR', 'fair_test_forest_model') }}",
    ],
) }}

{% set cutoff = as_of_date() %}
{% set test_start = "date_sub(" ~ cutoff ~ ", interval " ~ var('ml_fair_test_offset_days') ~ " day)" %}

with rows_ as (

    select * from {{ ref('ml_fair_test_rows') }}

),

test as (

    select * from rows_ where split = 'test'

),

typical_by_type as (

    select complaint_type, approx_quantiles(log_resolution_hours, 2)[offset(1)] as log_p50
    from rows_
    where split = 'train'
    group by complaint_type

),

predictions as (

    select 'Boosted tree' as model, true as chosen, log_resolution_hours as actual, predicted_log_resolution_hours as pred
    from ml.predict(model {{ ml_model_name('fair_test_boosted_model') }}, (select * from test))
    union all
    select 'Linear regression', false, log_resolution_hours, predicted_log_resolution_hours
    from ml.predict(model {{ ml_model_name('fair_test_linear_model') }}, (select * from test))
    union all
    select 'Random forest', false, log_resolution_hours, predicted_log_resolution_hours
    from ml.predict(model {{ ml_model_name('fair_test_forest_model') }}, (select * from test))
    union all
    select 'Typical time for the type', false, t.log_resolution_hours, b.log_p50
    from test t
    join typical_by_type b on t.complaint_type = b.complaint_type

),

-- how fair is the window: share of its requests still open today
openness as (

    select avg(if(r.is_closed, 0, 1)) as share_still_open
    from {{ ref('int_requests_enriched') }} r
    where r.created_date >= {{ test_start }}
      and r.created_date <  date_add({{ test_start }}, interval 30 day)
      and not r.is_duplicate

)

select
    p.model,
    any_value(p.chosen)                                   as chosen,
    avg(if(abs(p.actual - p.pred) <= ln(2), 1, 0))        as within_2x,
    exp(avg(abs(p.actual - p.pred)))                      as typical_miss,
    count(*)                                              as rows_scored,
    (select count(*) from rows_ where split = 'train')    as train_rows,
    {{ test_start }}                                      as test_start,
    date_add({{ test_start }}, interval 29 day)           as test_end,
    any_value(o.share_still_open)                         as share_still_open,
    current_timestamp()                                   as tested_at
from predictions p
cross join openness o
group by p.model
