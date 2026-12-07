FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE_PATH=/data/automation.sqlite3

WORKDIR /app
COPY pyproject.toml ./
COPY src/ ./src/
RUN python -m pip install --no-cache-dir . \
    && groupadd --gid 10001 automation \
    && useradd --uid 10001 --gid 10001 --no-create-home automation \
    && mkdir /data \
    && chown automation:automation /data

USER 10001:10001
ENTRYPOINT ["python", "-m", "personal_automation"]
