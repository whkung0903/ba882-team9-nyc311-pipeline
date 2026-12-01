# Container for the Streamlit dashboard, deployed to Cloud Run.
# Build context is dashboard/ (see dashboard/README.md, "Deploy to Cloud Run").
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    GCP_PROJECT=ba882-team9-fall26 \
    ML_DATASET=nyc311_ml

WORKDIR /app

# Install dependencies first so code-only changes reuse this layer.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Run as a non-root user.
RUN useradd --create-home appuser
USER appuser

# Cloud Run sends traffic to $PORT (8080 by default).
EXPOSE 8080
CMD ["sh", "-c", "exec streamlit run app.py --server.port=${PORT:-8080} --server.address=0.0.0.0"]
