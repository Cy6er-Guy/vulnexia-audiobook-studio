#!/usr/bin/env bash
# Stage only the build inputs of the PRIVATE Workspace repository, locally.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
target=workspace-build-context
files=(Dockerfile server.py extract.py engine.py links.py openapi.json
       scripts/patch_camoufox.py scripts/patch_cli.py
       public/index.html public/app.js public/style.css)
valid_source() {
  local dir=$1 file
  for file in "${files[@]}"; do
    [[ -f "$dir/$file" && ! -L "$dir/$file" ]] || return 1
  done
}
source_dir="${1:-${WORKSPACE_SOURCE_DIR:-}}"
if [[ -z "$source_dir" ]]; then
  for candidate in ./workspace-source ../../AI_local/Vulnexia-AI-Workspace-main ../../AI_local/Vulnexia-AI-Workspace; do
    if valid_source "$candidate"; then source_dir=$candidate; break; fi
  done
  if [[ -z "$source_dir" ]] && valid_source "$target" && [[ -f "$target/.vulnexia-staged" ]]; then
    echo "Using existing local Workspace build context."
    source_dir=$target
  fi
fi
if [[ -z "$source_dir" ]] || ! valid_source "$source_dir"; then
  echo "Workspace source not found or incomplete. The GitHub repository is private." >&2
  echo "Set WORKSPACE_SOURCE_DIR to your existing checkout/ZIP, or run:" >&2
  echo "  bash start.sh prepare-workspace /path/to/Vulnexia-AI-Workspace-main" >&2
  if [[ -n "$source_dir" ]]; then
    for file in "${files[@]}"; do
      [[ -f "$source_dir/$file" && ! -L "$source_dir/$file" ]] || echo "Missing or symlink: $file" >&2
    done
  fi
  exit 1
fi
# Never read or copy storage, credentials, config, or Git metadata.
# Refuse to replace an unmanaged directory and avoid recursive copies.
if [[ -e "$target" || -L "$target" ]]; then
  if [[ ! -d "$target" || -L "$target" || ! -f "$target/.vulnexia-staged" ]]; then
    echo "Refusing to overwrite unmanaged $target; move it aside first." >&2
    exit 1
  fi
fi
stage=$(mktemp -d .workspace-stage.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
for file in "${files[@]}"; do
  parent=$(dirname "$file")
  if [[ "$parent" != "." ]]; then install -d -m 755 "$stage/$parent"; fi
  install -m 644 "$source_dir/$file" "$stage/$file"
done
python3 scripts/patch_workspace_context.py "$stage"
install -m 644 scripts/workspace_ollama.py "$stage/workspace_ollama.py"
python3 scripts/patch_workspace_ollama.py "$stage"
# This context contains only the explicit allowlist already; exclusions are defense in depth.
printf '%s\n' '.vulnexia-staged' 'data/' 'certs/' 'secrets/' '.env*' '.git' '*.pem' '*.key' > "$stage/.dockerignore"
touch "$stage/.vulnexia-staged"
chmod 700 "$stage"
if [[ -d "$target" ]]; then rm -rf -- "$target"; fi
mv -- "$stage" "$target"
trap - EXIT
echo "Local Workspace build context ready (no repository credentials or runtime data copied)."
