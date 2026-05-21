# syntax=docker/dockerfile:1.7

# 1. Base image: slim Python 3.11 (small, official, supports our deps).
FROM python:3.11-slim AS base

# 2. Python runtime tuning.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# 3. System packages required to build/run a few wheels (asyncpg, bcrypt, etc.)
#    and curl for the healthcheck. Clean apt lists to keep the image small.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        libpq-dev \
        curl \
    && rm -rf /var/lib/apt/lists/*

# 4. Working directory inside the container.
WORKDIR /app

# 5. Copy ONLY requirements first, so Docker can cache this layer
#    and skip reinstalling deps when app code changes.
COPY requirements.txt ./
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

# 6. Copy the rest of the application code.
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./alembic.ini
COPY start.sh ./start.sh
RUN chmod +x ./start.sh

# 7. Create a non-root user and own the app dir. Running as root inside a
#    container is a security risk if the process is ever compromised.
RUN useradd --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /app
USER appuser

# 8. Document the port the container listens on (informational only).
EXPOSE 8000

# 9. Start both the API (uvicorn) and the durable job worker (arq) under a
#    small bash supervisor. The worker is the sole publisher of live SSE
#    events — running uvicorn alone leaves the browser deaf to call lifecycle
#    updates and inbound-call push notifications.
CMD ["./start.sh"]
