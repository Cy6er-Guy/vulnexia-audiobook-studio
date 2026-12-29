#!/usr/bin/env bash
# Installs the upstream stack separately to protect existing Audiobook volumes.
set -euo pipefail
cd "$(dirname "$0")/.."
port="${POSTIZ_PORT:-45678}"
[[ "$port" =~ ^[0-9]+$ ]] && ((port>=1024 && port<=65535)) || { echo "Port invalide"; exit 1; }
if [[ ! -d postiz-stack/.git ]]; then
  git clone https://github.com/gitroomhq/postiz-docker-compose.git postiz-stack
fi
cd postiz-stack
git rev-parse HEAD
if [[ ! -f .env.audiobook ]]; then
  umask 077
  printf 'POSTIZ_PORT=%s\nPOSTIZ_PUBLIC_URL=http://localhost:%s\nPOSTIZ_JWT=%s\nPOSTIZ_DB_PASSWORD=%s\nYOUTUBE_CLIENT_ID=\nYOUTUBE_CLIENT_SECRET=\nPOSTIZ_DISABLE_REGISTRATION=false\n' "$port" "$port" "$(openssl rand -hex 32)" "$(openssl rand -hex 24)" > .env.audiobook
  echo "Configurer .env.audiobook (URL HTTPS publique pour OAuth si nécessaire, identifiants Google), puis relancer."
  exit 0
fi
docker network inspect vulnexia-audiobook-postiz-link >/dev/null 2>&1 || docker network create vulnexia-audiobook-postiz-link >/dev/null
cat > compose.audiobook.yaml <<'YAML'
services:
  postiz:
    container_name: !reset null
    ports: !override ["127.0.0.1:${POSTIZ_PORT}:5000"]
    environment:
      MAIN_URL: "${POSTIZ_PUBLIC_URL}"
      FRONTEND_URL: "${POSTIZ_PUBLIC_URL}"
      NEXT_PUBLIC_BACKEND_URL: "${POSTIZ_PUBLIC_URL}/api"
      JWT_SECRET: "${POSTIZ_JWT}"
      DATABASE_URL: "postgresql://postiz-user:${POSTIZ_DB_PASSWORD}@postiz-postgres:5432/postiz-db-local"
      YOUTUBE_CLIENT_ID: "${YOUTUBE_CLIENT_ID}"
      YOUTUBE_CLIENT_SECRET: "${YOUTUBE_CLIENT_SECRET}"
      DISABLE_REGISTRATION: "${POSTIZ_DISABLE_REGISTRATION}"
    networks:
      postiz-network: {}
      temporal-network: {}
      audiobook-link:
        aliases: [postiz]
  postiz-postgres:
    container_name: !reset null
    environment:
      POSTGRES_PASSWORD: "${POSTIZ_DB_PASSWORD}"
  postiz-redis:
    container_name: !reset null
  temporal:
    container_name: !reset null
    ports: !reset []
  temporal-elasticsearch:
    container_name: !reset null
  temporal-postgresql:
    container_name: !reset null
  temporal-admin-tools:
    container_name: !reset null
  temporal-ui:
    container_name: !reset null
    ports: !reset []
networks:
  temporal-network:
    name: vulnexia-audiobook-postiz-temporal
  audiobook-link:
    external: true
    name: vulnexia-audiobook-postiz-link
YAML
docker compose --env-file .env.audiobook -p vulnexia-audiobook-postiz -f docker-compose.yaml -f compose.audiobook.yaml up -d
