"""Load raw extracts from GCS into BigQuery.

Raw tables keep every API field as STRING; typing happens in dbt staging.
Each table is partitioned by `_run_date`, and every load overwrites only
its own day's partition, so re-running a day never creates duplicates.
"""

from datetime import date

from google.cloud import bigquery

# Fields of dataset erm2-nwe9. Fields missing from a given row load as NULL;
# fields the API adds later are ignored until we add them here.
RAW_FIELDS = [
    "unique_key",
    "created_date",
    "closed_date",
    "agency",
    "agency_name",
    "complaint_type",
    "descriptor",
    "location_type",
    "incident_zip",
    "incident_address",
    "street_name",
    "cross_street_1",
    "cross_street_2",
    "intersection_street_1",
    "intersection_street_2",
    "address_type",
    "city",
    "landmark",
    "facility_type",
    "status",
    "due_date",
    "resolution_description",
    "resolution_action_updated_date",
    "community_board",
    "council_district",
    "police_precinct",
    "bbl",
    "borough",
    "x_coordinate_state_plane",
    "y_coordinate_state_plane",
    "open_data_channel_type",
    "park_facility_name",
    "park_borough",
    "vehicle_type",
    "taxi_company_borough",
    "taxi_pick_up_location",
    "bridge_highway_name",
    "bridge_highway_direction",
    "road_ramp",
    "bridge_highway_segment",
    "latitude",
    "longitude",
]

RAW_SCHEMA = [bigquery.SchemaField(f, "STRING") for f in RAW_FIELDS] + [
    bigquery.SchemaField("_stream", "STRING"),
    bigquery.SchemaField("_run_date", "DATE", mode="REQUIRED"),
    bigquery.SchemaField("_loaded_at", "TIMESTAMP", mode="REQUIRED"),
]


def ensure_raw_table(client: bigquery.Client, table_id: str) -> None:
    table = bigquery.Table(table_id, schema=RAW_SCHEMA)
    table.time_partitioning = bigquery.TimePartitioning(
        type_=bigquery.TimePartitioningType.DAY, field="_run_date"
    )
    table.clustering_fields = ["unique_key"]
    client.create_table(table, exists_ok=True)


def load_partition(
    gcs_uri: str,
    table_id: str,
    run_date: date,
    project: str,
    location: str,
    credentials=None,
) -> int:
    """Replace one `_run_date` partition with the file at `gcs_uri`."""
    client = bigquery.Client(project=project, credentials=credentials, location=location)
    ensure_raw_table(client, table_id)

    job_config = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
        schema=RAW_SCHEMA,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE,
        ignore_unknown_values=True,
    )
    destination = f"{table_id}${run_date.strftime('%Y%m%d')}"
    job = client.load_table_from_uri(gcs_uri, destination, job_config=job_config)
    job.result()
    return job.output_rows or 0
