#!/usr/bin/env bash
# Integrated Workspace launcher. Never delete existing project volumes.
set -euo pipefail
cd "$(dirname "$0")"
compose_files=(-f docker-compose.yml)
compose() { docker compose "${compose_files[@]}" "$@"; }
case "${1:-up}" in
  up)
    if [[ ! -f .env ]]; then
      cp .env.example .env
      echo "Configure STUDIO_PASSWORD in .env, then run bash start.sh up."
      exit 1
    fi
    bash scripts/prepare_postiz.sh
    bash scripts/prepare_workspace.sh
    compose config --quiet
    compose up -d --build
    compose ps -a
    ;;
  upgrade)
    if [[ ! -f .env ]]; then
      echo "Existing .env required. For a fresh install use bash start.sh up."
      exit 1
    fi
    bash scripts/prepare_postiz.sh
    bash scripts/prepare_workspace.sh
    compose config --quiet
    # Explicit migration to bundled Workspace; preserve all other env settings.
    # This operation never replaces the existing Studio password.
    backup=".env.before-workspace.$(date +%Y%m%d%H%M%S)"
    cp -p .env "$backup"
    chmod 600 "$backup" .env
    sed -i '/^LLM_PROVIDER=/d; /^INSTALL_GOOGLE_AI=/d' .env
    printf '\nLLM_PROVIDER=workspace\nINSTALL_GOOGLE_AI=0\n' >> .env
    compose build workspace
    # Reuse previously built Studio images, with updated Python/JS source.
    compose -f compose.source.yml up -d --no-build workspace postiz
    compose -f compose.source.yml up -d --no-build --force-recreate web worker autopilot
    compose ps -a
    compose exec -T worker python scripts/check_workspace_ai.py --health-only
    ;;
  prepare-workspace) bash scripts/prepare_workspace.sh "${2:-}" ;;
  status) compose ps -a ;;
  logs) compose logs -f workspace worker autopilot postiz ;;
  check) compose exec -T worker python scripts/check_workspace_ai.py --health-only ;;
  test-ai) shift; compose exec -T worker python scripts/check_workspace_ai.py --multi "$@" ;;
  workspace-password) compose exec -T workspace cat /app/secrets/admin_password ;;
  stop) compose stop ;;
  *) echo "Usage: $0 [up|upgrade|prepare-workspace [source-dir]|status|logs|check|test-ai|workspace-password|stop]"; exit 1 ;;
esac
