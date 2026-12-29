#!/usr/bin/env bash
# Integrated Workspace launcher. Never delete existing project volumes.
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-up}" in
  up)
    if [[ ! -f .env ]]; then
      cp .env.example .env
      echo "Configure STUDIO_PASSWORD in .env, then run bash start.sh up."
      exit 1
    fi
    bash scripts/prepare_workspace.sh
    docker compose up -d --build
    docker compose ps -a
    ;;
  upgrade)
    if [[ ! -f .env ]]; then
      echo "Existing .env required. For a fresh install use bash start.sh up."
      exit 1
    fi
    bash scripts/prepare_workspace.sh
    # Explicit migration to bundled Workspace; preserve all other env settings.
    # This operation never replaces the existing Studio password.
    backup=".env.before-workspace.$(date +%Y%m%d%H%M%S)"
    cp -p .env "$backup"
    chmod 600 "$backup" .env
    sed -i '/^LLM_PROVIDER=/d; /^INSTALL_GOOGLE_AI=/d' .env
    printf '\nLLM_PROVIDER=workspace\nINSTALL_GOOGLE_AI=0\n' >> .env
    docker compose build workspace
    # Reuse previously built Studio images, with updated Python/JS source.
    docker compose -f docker-compose.yml -f compose.source.yml up -d --no-build workspace
    docker compose -f docker-compose.yml -f compose.source.yml up -d --no-build --force-recreate web worker
    docker compose ps -a
    docker compose exec -T worker python scripts/check_workspace_ai.py --health-only
    ;;
  prepare-workspace) bash scripts/prepare_workspace.sh "${2:-}" ;;
  status) docker compose ps -a ;;
  logs) docker compose logs -f workspace worker ;;
  check) docker compose exec -T worker python scripts/check_workspace_ai.py --health-only ;;
  test-ai) shift; docker compose exec -T worker python scripts/check_workspace_ai.py --multi "$@" ;;
  workspace-password) docker compose exec -T workspace cat /app/secrets/admin_password ;;
  stop) docker compose stop ;;
  *) echo "Usage: $0 [up|upgrade|prepare-workspace [source-dir]|status|logs|check|test-ai|workspace-password|stop]"; exit 1 ;;
esac
