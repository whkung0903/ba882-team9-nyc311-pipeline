FROM astrocrpublic.azurecr.io/runtime:3.3-9

# dbt runs from its own virtualenv so its dependencies never clash with
# Airflow's (same pattern as the course's in-class project). The nyc311_dbt
# DAG calls /usr/local/airflow/dbt_venv/bin/dbt.
RUN python -m venv dbt_venv && \
    dbt_venv/bin/pip install --no-cache-dir dbt-bigquery
