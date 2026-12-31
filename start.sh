#!/usr/bin/env bash
# Integrated Workspace launcher. Never delete existing project volumes.
set -euo pipefail
cd "$(dirname "$0")"
compose_files=(-f docker-compose.yml)
compose() { docker compose "${compose_files[@]}" "$@"; }
# Read resolved settings without sourcing .env or printing secrets.
workspace_engine() {
    compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["workspace"]["environment"]["WORKSPACE_ENGINE"])'
}
prepare_local_ai() {
    local engine
    engine=$(workspace_engine)
    case "$engine" in
      google_ai) return 0 ;;
      ollama) ;;
      *) echo "Invalid WORKSPACE_ENGINE." >&2; return 1 ;;
    esac
    compose --profile workspace-local up -d --wait --no-deps workspace-ollama
    # Pull once; preserve the model cache and work offline on subsequent starts.
    compose --profile workspace-local exec -T workspace-ollama sh -ec '
      model="$WORKSPACE_OLLAMA_MODEL"
      if ! ollama show "$model" >/dev/null 2>&1; then
        ollama pull "$model"
      fi
      ollama show "$model" >/dev/null
      echo "Local text model ready: $model"
    '
}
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
    prepare_local_ai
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
    prepare_local_ai
    compose build workspace
    # Reuse previously built Studio images, with updated Python/JS source.
    compose -f compose.source.yml up -d --no-build workspace postiz
    compose -f compose.source.yml up -d --no-build --force-recreate web worker autopilot
    compose ps -a
    compose exec -T worker python scripts/check_workspace_ai.py --health-only
    ;;
  local-ai)
    if [[ $(workspace_engine) != ollama ]]; then
      echo "Set WORKSPACE_ENGINE=ollama in .env first." >&2
      exit 1
    fi
    compose config --format json | python3 -c '
import json,sys
services=json.load(sys.stdin)["services"]
env=services["worker"]["environment"]
if env.get("LLM_PROVIDER")!="workspace":
    raise SystemExit("Configurer LLM_PROVIDER=workspace.")
if int(env.get("WORKSPACE_TIMEOUT","700"))<=int(services["workspace"]["environment"]["WORKSPACE_OLLAMA_TIMEOUT"]):
    raise SystemExit("WORKSPACE_TIMEOUT doit dépasser WORKSPACE_OLLAMA_TIMEOUT.")
'
    # Existing installation: do not restart while a cycle or recurring campaign is active.
    compose exec -T worker python -c '
from app import autopilot as a
from app.queueing import queue
from rq.registry import StartedJobRegistry
q=queue()
if any(c["settings"]["enabled"] for c in a.campaigns()) or any(r["state"] in a.ACTIVE for r in a.history(1000)) or q.count or StartedJobRegistry(queue=q).count:
    raise SystemExit("Mettre les chaînes en pause et attendre la fin des traitements.")
'
    bash scripts/prepare_workspace.sh
    prepare_local_ai
    compose build workspace
    compose up -d --no-build --no-deps --force-recreate --wait workspace
    compose -f compose.source.yml up -d --no-build --no-deps --force-recreate web worker autopilot
    compose exec -T worker python scripts/check_workspace_ai.py --health-only --expect-engine ollama
    ;;
  prepare-workspace) bash scripts/prepare_workspace.sh "${2:-}" ;;
  status) compose ps -a ;;
  logs) compose logs -f workspace worker autopilot postiz ;;
  check) compose exec -T worker python scripts/check_workspace_ai.py --health-only ;;
  test-ai) shift; compose exec -T worker python scripts/check_workspace_ai.py --multi "$@" ;;
  workspace-password) compose exec -T workspace cat /app/secrets/admin_password ;;
  stop) compose stop ;;
  *) echo "Usage: $0 [up|upgrade|local-ai|prepare-workspace [source-dir]|status|logs|check|test-ai|workspace-password|stop]"; exit 1 ;;
esac
