#!/bin/bash
set -e
alembic upgrade head
arq app.worker.WorkerSettings &
uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips="*" &
wait -n
exit 1