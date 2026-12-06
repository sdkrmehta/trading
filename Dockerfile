# syntax=docker/dockerfile:1

# ==============================================================================
# Unified Single-Container Build: Next.js Frontend + FastAPI Backend + Worker
# ==============================================================================

FROM node:24-bookworm-slim AS web-builder
WORKDIR /build/apps/web
ENV NEXT_TELEMETRY_DISABLED=1

COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci

COPY apps/web/ ./
RUN npm run build

# ------------------------------------------------------------------------------
FROM python:3.11-slim-bookworm AS api-builder
WORKDIR /app/apps/api
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

RUN pip install --no-cache-dir uv

COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY apps/api/src ./src
RUN uv sync --frozen --no-dev

# ------------------------------------------------------------------------------
FROM python:3.11-slim-bookworm AS runtime
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    INTERNAL_API_PORT=8000 \
    PORT=3000 \
    PYTHONPATH=/app/apps/api/src \
    PATH="/app/apps/api/.venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        supervisor \
        tzdata \
    && rm -rf /var/lib/apt/lists/*

# Copy Node.js 24 runtime for Next.js standalone server (same Debian Bookworm base)
COPY --from=web-builder /usr/local/bin/node /usr/local/bin/node
RUN node --version

# Non-root application user used by Supervisor for all runtime processes
RUN groupadd --system appuser \
    && useradd --system --gid appuser --create-home --home-dir /home/appuser appuser

# Backend virtual environment & application source
COPY --from=api-builder /app/apps/api/.venv /app/apps/api/.venv
COPY --from=api-builder /app/apps/api/src /app/apps/api/src
COPY --from=api-builder /app/apps/api/pyproject.toml /app/apps/api/pyproject.toml

# Frontend standalone bundle & static assets
COPY --from=web-builder /build/apps/web/.next/standalone /app/apps/web/
COPY --from=web-builder /build/apps/web/.next/static /app/apps/web/.next/static
COPY --from=web-builder /build/apps/web/public /app/apps/web/public

# Process supervisor & startup entrypoint
COPY docker/ /app/docker/
RUN sed -i 's/\r$//' /app/docker/entrypoint.sh /app/docker/supervisord.conf \
    && chmod +x /app/docker/entrypoint.sh \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD sh -c 'curl -fsS "http://127.0.0.1:${PORT:-3000}/api/v1/health" >/dev/null || exit 1'

ENTRYPOINT ["/app/docker/entrypoint.sh"]
