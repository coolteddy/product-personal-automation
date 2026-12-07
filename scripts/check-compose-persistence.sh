#!/usr/bin/env sh
set -eu

repo=$(CDPATH= cd "$(dirname "$0")/.." && pwd)
scratch=$(mktemp -d)
project="automation-check-$(basename "$scratch" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9')"

cleanup() {
    docker compose -p "$project" down --volumes --rmi local
}

cd "$scratch"
cp "$repo/compose.yaml" "$repo/Dockerfile" "$repo/.dockerignore" "$repo/pyproject.toml" .
cp -R "$repo/src" ./src
touch .env
docker compose -p "$project" config --quiet
trap cleanup EXIT
docker compose -p "$project" build automation
docker compose -p "$project" run --rm --no-deps --entrypoint python automation -c '
from pathlib import Path
from personal_automation.database import SQLiteStore
SQLiteStore(Path("/data/smoke.sqlite3")).set_offset(42)
'
docker compose -p "$project" run --rm --no-deps --entrypoint python automation -c '
from pathlib import Path
from personal_automation.database import SQLiteStore
store = SQLiteStore(Path("/data/smoke.sqlite3"))
if store.status()["telegram_offset"] != 42:
    raise SystemExit("SQLite cursor did not survive container replacement")
print("SQLite cursor survived container replacement")
'
