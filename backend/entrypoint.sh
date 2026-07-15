#!/bin/sh
set -e

# Run migrations before serving. Runs as the admin/superuser role (see
# app/config.py — ADMIN_DATABASE_URL) since DDL requires ownership privileges
# the restricted runtime role deliberately lacks.
alembic upgrade head

exec uvicorn app.main:app --host 0.0.0.0 --port 8000
