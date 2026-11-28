#!/usr/bin/env bash
set -euo pipefail

# Project root = directory this script lives in
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="$PROJECT_DIR/.env"
MIGRATIONS_DIR="$PROJECT_DIR/app/migrations"

# Load environment variables
[ -f "$ENV_FILE" ] || { echo "Error: $ENV_FILE not found" >&2; exit 1; }
set -a
source "$ENV_FILE"
set +a

# Validate database connection
: "${DATABASE_URL:?DATABASE_URL is missing from .env}"
echo "DATABASE_URL loaded successfully"

# Check goose installation
command -v goose >/dev/null 2>&1 || {
    echo "Error: goose is not installed or not in PATH" >&2
    exit 1
}

# Check migrations directory
[ -d "$MIGRATIONS_DIR" ] || { echo "Error: $MIGRATIONS_DIR not found" >&2; exit 1; }

# Command defaults to "up"; extra args pass through (e.g. down-to 0)
CMD="${1:-up}"
shift || true

run_goose() {
    goose -dir "$MIGRATIONS_DIR" postgres "$DATABASE_URL" "$@"
}

echo "Status before:"
run_goose status

echo "Running: goose $CMD $*"
run_goose "$CMD" "$@"

echo "Status after:"
run_goose status

echo "Done."
