#!/usr/bin/env bash
# Generate credentials once, never change existing database passwords.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env ]] || { echo "Créer .env avant le lancement"; exit 1; }
umask 077
chmod 600 .env
for key in POSTIZ_JWT POSTIZ_DB_PASSWORD POSTIZ_TEMPORAL_PASSWORD; do
  if ! grep -Eq "^${key}=.+" .env; then
    sed -i "/^${key}=/d" .env
    printf '\n%s=%s\n' "$key" "$(openssl rand -hex 32)" >> .env
  fi
done
# Refuse to expose an open registration service on an external host interface.
bind=$(sed -n 's/^POSTIZ_BIND_IP=//p' .env | tail -1)
disable=$(sed -n 's/^POSTIZ_DISABLE_REGISTRATION=//p' .env | tail -1)
if [[ "${bind:-127.0.0.1}" != 127.0.0.1 && "${disable:-false}" != true ]]; then
  echo "Postiz : fermer les inscriptions avant d'exposer le port (POSTIZ_DISABLE_REGISTRATION=true)."
  exit 1
fi
