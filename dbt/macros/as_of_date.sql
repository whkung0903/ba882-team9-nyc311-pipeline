{#
    The "today" for our marts: the latest day whose data looks complete.

    NYC Open Data fills in each day gradually, so the newest 1-2 days in raw are
    partial (README). A day counts as complete if it has at least half of a
    normal (median) day's requests. Using this instead of current_date() also
    keeps ages right if the pipeline falls behind.

    Pin it with: dbt build --vars '{as_of_date: 2026-10-17}'
#}
{% macro as_of_date() %}
    {%- if var('as_of_date') -%}
        date('{{ var("as_of_date") }}')
    {%- else -%}
        (
            with daily as (
                select created_date, count(*) as n_requests
                from {{ ref('int_requests_enriched') }}
                where created_date >= '{{ var("history_start_date") }}'
                group by created_date
            )
            select max(created_date)
            from daily
            where n_requests >= 0.5 * (select approx_quantiles(n_requests, 2)[offset(1)] from daily)
        )
    {%- endif -%}
{% endmacro %}
