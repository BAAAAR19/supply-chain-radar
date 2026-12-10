FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md ./
COPY common common
COPY ingest ingest
COPY graph graph
COPY ml ml
COPY serving serving
COPY stream stream
COPY monitoring monitoring
COPY dbt dbt
RUN pip install --no-cache-dir ".[ml,serve,stream,dbt]"
COPY artifacts/model artifacts/model
ENV PORT=8080 PYTHONUNBUFFERED=1
# The API by default; the scoring job overrides the command with `python -m serving.score`.
CMD ["sh", "-c", "uvicorn serving.app:app --host 0.0.0.0 --port ${PORT}"]
