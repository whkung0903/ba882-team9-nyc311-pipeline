"""Central configuration for the NYC 311 pipeline.

All values come from environment variables so the same code runs in
Cloud Shell (`astro dev start`, values from `.env`) and on Astro
(values from the Deployment's Environment Variables).
"""

import json
import os

from google.oauth2 import service_account

GCP_PROJECT = os.getenv("GCP_PROJECT", "ba882-team9-fall26")
GCS_BUCKET = os.getenv("GCS_BUCKET", "team9-ba882-fall26-nyc311")
BQ_RAW_DATASET = os.getenv("BQ_RAW_DATASET", "nyc311_raw")
BQ_LOCATION = os.getenv("BQ_LOCATION", "us-central1")

NYC311_APP_TOKEN = os.getenv("NYC311_APP_TOKEN")

# How many days behind the run date we extract. 1 = "yesterday".
NYC311_LAG_DAYS = int(os.getenv("NYC311_LAG_DAYS", "1"))

# The two extraction streams and the API field each one filters on.
#   created -> new requests opened that day
#   updated -> requests whose resolution/status changed that day
STREAMS = {
    "created": "created_date",
    "updated": "resolution_action_updated_date",
}


def raw_table_id(stream: str) -> str:
    """Fully-qualified BigQuery table id for a stream's raw table."""
    return f"{GCP_PROJECT}.{BQ_RAW_DATASET}.service_requests_{stream}"


def get_credentials():
    """Return explicit service-account credentials, or None for ADC.

    - On Astro: set GCP_SA_KEY_JSON (marked secret) to the full JSON
      content of the service-account key.
    - In Cloud Shell: leave it unset; the Google client libraries fall
      back to GOOGLE_APPLICATION_CREDENTIALS / your gcloud login.
    """
    key_json = os.getenv("GCP_SA_KEY_JSON")
    if not key_json:
        return None
    return service_account.Credentials.from_service_account_info(json.loads(key_json))
