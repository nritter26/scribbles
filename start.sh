#!/usr/bin/env bash
set -euo pipefail

cleanup() {
    echo "Stopping dev server"
    if [[ -n "${UVICORN_PID:-}" ]]; then
        # Force-kill any child processes spawned by Uvicorn, then Uvicorn itself
        pkill -9 -P "$UVICORN_PID" 2>/dev/null || true
        kill -9 "$UVICORN_PID" 2>/dev/null || true
    fi
}

trap cleanup EXIT INT TERM

.venv/bin/uvicorn app.main:app --reload --env-file .env &
UVICORN_PID=$!
wait "$UVICORN_PID"
