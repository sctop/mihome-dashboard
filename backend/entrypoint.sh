#!/bin/sh
set -e

echo "[entrypoint] Running Alembic database migrations..."
alembic upgrade head

echo "[entrypoint] Starting application..."
exec "$@"
