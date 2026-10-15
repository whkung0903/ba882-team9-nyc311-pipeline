"""Write raw extracts to Google Cloud Storage."""

from datetime import date

from google.cloud import storage


def blob_path(stream: str, run_date: date) -> str:
    """nyc311/raw/service_requests_{stream}/date=YYYY-MM-DD/data.json"""
    return f"nyc311/raw/service_requests_{stream}/date={run_date.isoformat()}/data.json"


def upload_ndjson(
    content: str, bucket_name: str, path: str, project: str, credentials=None
) -> str:
    """Upload (overwrite) one partition file and return its gs:// URI."""
    client = storage.Client(project=project, credentials=credentials)
    blob = client.bucket(bucket_name).blob(path)
    blob.upload_from_string(content, content_type="application/x-ndjson")
    return f"gs://{bucket_name}/{path}"
