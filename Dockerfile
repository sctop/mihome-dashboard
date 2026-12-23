# syntax=docker/dockerfile:1

# ==============================================================================
# Stage 1: Frontend build (Vue 3 + TypeScript + Vite)
# ==============================================================================
FROM --platform=$BUILDPLATFORM node:22-alpine AS frontend-build
WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci || npm install

COPY frontend/ ./
RUN npm run build

# ==============================================================================
# Stage 2: Backend base (Python 3.12)
# ==============================================================================
FROM python:3.12-slim AS backend-base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libpq-dev ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY backend/pyproject.toml ./
RUN mkdir -p app && touch app/__init__.py && pip install --upgrade pip && pip install .

COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
COPY backend/entrypoint.sh ./entrypoint.sh
RUN sed -i 's/\r$//' /app/entrypoint.sh && chmod +x /app/entrypoint.sh && mkdir -p /app/data/secrets /app/data/spec_cache

# ==============================================================================
# Stage 3: Collector service
# ==============================================================================
FROM backend-base AS collector
CMD ["python", "-m", "app.collector.main"]

# ==============================================================================
# Stage 4: Web API + Frontend SPA service
# ==============================================================================
FROM backend-base AS web
COPY --from=frontend-build /frontend/dist /app/static
EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
