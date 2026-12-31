#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/prepare_postiz.sh
docker compose config --quiet
docker compose up -d postiz
