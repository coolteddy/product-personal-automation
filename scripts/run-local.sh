#!/usr/bin/env sh
set -eu

cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
    printf '%s\n' 'Create a local .env with your Telegram settings first.' >&2
    exit 1
fi

exec docker compose up --build -d
