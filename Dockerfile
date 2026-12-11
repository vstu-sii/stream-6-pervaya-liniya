FROM python:3.12-slim AS base
WORKDIR /srv
COPY app/ app/
COPY ml/ ml/
COPY database/schema.sql database/schema.sql
COPY data/knowledge/lab5.jsonl knowledge/lab5.jsonl
COPY frontend/index.html frontend/app.js frontend/style.css frontend/
RUN install -d -o 65534 -g 65534 /srv/data
ENV APP_DB_PATH=/srv/data/triage.sqlite3 APP_KNOWLEDGE_PATH=/srv/knowledge/lab5.jsonl
USER 65534:65534
EXPOSE 8000
CMD ["python", "-m", "app.server", "--host", "0.0.0.0"]

FROM base AS monitored
USER root
COPY monitoring/requirements.txt monitoring/requirements.txt
RUN pip install --no-cache-dir -r monitoring/requirements.txt
USER 65534:65534

FROM base AS app
