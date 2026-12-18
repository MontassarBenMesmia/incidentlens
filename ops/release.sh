#!/usr/bin/env bash
# Switch both app images together and restore the previous pair if the smoke test fails.
set -eu
cd "$(dirname "$0")/.."
new=${1:?Pass a locally built immutable tag}
old=${2:?Pass a known-good tag}
deploy() {
  TAG="$1" docker compose up -d --no-build --wait --wait-timeout 150 api simulator &&
  python verify.py smoke
}
if ! deploy "$new"; then
  echo 'Smoke failed. Restoring previous application images.'
  deploy "$old"
  exit 1
fi

