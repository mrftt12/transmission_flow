#!/bin/sh
# Xcode Cloud runs this right after cloning, before it resolves Swift packages
# and builds. The Xcode project bundles three files that Capacitor generates and
# ios/.gitignore keeps out of git (App/App/public, capacitor.config.json and
# config.xml), so a fresh clone cannot build until the web app has been built
# and synced into the iOS project.
#
# Optional: set GOOGLE_MAPS_PLATFORM_KEY in the workflow's environment variables
# to enable the Google Maps view (see scripts/write-mobile-config.mjs).
set -eu

NODE_FORMULA="node@26"

REPO_ROOT="${CI_PRIMARY_REPOSITORY_PATH:-$(cd "$(dirname "$0")/../../.." && pwd)}"

# Xcode Cloud runners ship Homebrew but not Node.js.
if ! command -v node >/dev/null 2>&1; then
  export HOMEBREW_NO_INSTALL_CLEANUP=1
  brew install "$NODE_FORMULA"
  PATH="$(brew --prefix "$NODE_FORMULA")/bin:$PATH"
  export PATH
fi

cd "$REPO_ROOT"
npm ci
npm run cap:sync:ios
