#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
CAPACITOR_CLI="${PROJECT_DIR}/node_modules/.bin/cap"
WEB_DIR="${PROJECT_DIR}/dist/app/browser"

cd "$PROJECT_DIR"

if ! command -v node >/dev/null 2>&1; then
  printf 'ERROR: Node.js is required.\n' >&2
  exit 1
fi

node_major="$(node -p 'Number(process.versions.node.split(".")[0])')"
if (( node_major < 22 )); then
  printf 'ERROR: Capacitor 8 requires Node.js 22 or newer; found %s.\n' "$(node --version)" >&2
  exit 1
fi

if [[ ! -x "$CAPACITOR_CLI" ]]; then
  printf 'ERROR: Capacitor CLI is not installed. Run npm ci first.\n' >&2
  exit 1
fi

printf 'Building static Angular assets for Capacitor...\n'
npm run build:mobile
node scripts/write-mobile-config.mjs

if [[ ! -s "${WEB_DIR}/index.html" ]]; then
  printf 'ERROR: Mobile build did not create %s/index.html.\n' "$WEB_DIR" >&2
  exit 1
fi

printf 'Synchronizing Capacitor%s...\n' "${1:+ ($1)}"
"$CAPACITOR_CLI" sync "$@"
"$CAPACITOR_CLI" doctor "$@"
