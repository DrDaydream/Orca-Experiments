#!/usr/bin/env bash
# Clone all 5 locked protocol branches from the unified Orca-Experiments repository
# into protocols/{Orca-B,Orca-A,Bullshark,Mysticeti,Mahi-Mahi}.
# Safe to re-run (skips directories that already exist, e.g., in the Zenodo archive).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROTO_DIR="$ROOT/protocols"
mkdir -p "$PROTO_DIR"

REPO_URL="${1:-${ORCA_REPO_URL:-}}"
if [ -z "$REPO_URL" ] && [ -d "$ROOT/.git" ]; then
  REPO_URL="$(git -C "$ROOT" remote get-url origin 2>/dev/null || true)"
fi
if [ -z "$REPO_URL" ]; then
  echo "Usage: ./clone_protocols.sh <git-repo-url>"
  echo "   or: ORCA_REPO_URL=<git-repo-url> ./clone_protocols.sh"
  exit 1
fi

declare -a MAP=(
  "orca-b:Orca-B"
  "orca-a:Orca-A"
  "bullshark:Bullshark"
  "mysticeti:Mysticeti"
  "mahi-mahi:Mahi-Mahi"
)

for entry in "${MAP[@]}"; do
  branch="${entry%%:*}"
  dir="${entry##*:}"
  target="$PROTO_DIR/$dir"
  if [ -d "$target" ] && [ -n "$(ls -A "$target" 2>/dev/null)" ]; then
    echo "[SKIP] $target already exists."
    continue
  fi
  echo "[CLONE] branch '$branch' -> $target"
  git clone --branch "$branch" --single-branch "$REPO_URL" "$target"
done

echo "=== All 5 protocol directories are ready under $PROTO_DIR ==="
