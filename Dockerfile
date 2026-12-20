# ---------- build stage ----------
FROM python:3.14-slim AS builder

WORKDIR /app

# Install uv for fast, reproducible dependency resolution.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

# Copy project metadata required for dependency sync and wheel build.
COPY pyproject.toml uv.lock README.md ./

# Install production dependencies into a virtual environment.
RUN uv sync --frozen --no-dev --no-install-project

# Copy application source.
COPY src/ src/

# Build a wheel and install it into the venv so the package and console script
# (`netping-exporter`) land cleanly in site-packages / .venv/bin.
RUN uv build --wheel --out-dir /tmp/dist && \
    uv pip install --no-deps /tmp/dist/*.whl

# ---------- runtime stage ----------
FROM python:3.14-slim

# Non-root UID/GID 1000 — numeric for Kubernetes `runAsNonRoot`.
ARG APP_UID=1000
ARG APP_GID=1000

WORKDIR /app

# Copy the virtual environment from the builder.
COPY --from=builder /app/.venv .venv

RUN groupadd --gid "${APP_GID}" app && \
    useradd --uid "${APP_UID}" --gid app --create-home --home-dir /home/app --shell /bin/bash app && \
    chown -R app:app /app /home/app

# Application & logging defaults (mapped to src/netping_exporter/settings.py)
ENV NPE_APP_NAME=netping-exporter \
    NPE_ENVIRONMENT=dev \
    NPE_DEBUG=false \
    NPE_LOG_LEVEL=INFO

# NetPing target connection & HTTP Basic Auth defaults
ENV NPE_HOST=127.0.0.1 \
    NPE_PORT=80 \
    NPE_TIMEOUT=10.0 \
    NPE_POLL_INTERVAL=90.0 \
    NETPING_USER=admin \
    NETPING_PASSWORD=password

# HTTP server & health probe defaults
ENV NPE_PROMETHEUS_PORT=9090 \
    NPE_LIVEZ_MAX_UPDATE_AGE_SECONDS=900.0 \
    NPE_LIVEZ_UNHEALTHY_SECONDS=600.0 \
    NPE_STATUS_RATIO_THRESHOLD=0.60

# Container runtime defaults
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/app \
    PATH="/app/.venv/bin:$PATH"

# Numeric UID required: Kubernetes `runAsNonRoot` cannot verify a named USER.
USER ${APP_UID}:${APP_GID}

EXPOSE 9090

ENTRYPOINT ["netping-exporter"]
