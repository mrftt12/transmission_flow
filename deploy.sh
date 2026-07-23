#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PROJECT_ID="${GCP_PROJECT_ID:-pspsopsgit-22535999-367b6}"
REGION="${GCP_REGION:-us-west1}"
REGISTRY="${GCR_REGISTRY:-gcr.io}/${PROJECT_ID}"
BACKEND_SERVICE="${BACKEND_SERVICE:-tflow-backend}"
FRONTEND_SERVICE="${FRONTEND_SERVICE:-tflow-frontend}"

git_revision="$(git rev-parse --short=12 HEAD 2>/dev/null || printf 'unversioned')"
IMAGE_TAG="${IMAGE_TAG:-${git_revision}-$(date -u +%Y%m%d%H%M%S)}"
BACKEND_IMAGE="${REGISTRY}/${BACKEND_SERVICE}:${IMAGE_TAG}"
FRONTEND_IMAGE="${REGISTRY}/${FRONTEND_SERVICE}:${IMAGE_TAG}"

BACKEND_MEMORY="${BACKEND_MEMORY:-4Gi}"
BACKEND_CPU="${BACKEND_CPU:-2}"
BACKEND_TIMEOUT="${BACKEND_TIMEOUT:-900s}"
BACKEND_MAX_INSTANCES="${BACKEND_MAX_INSTANCES:-1}"
FRONTEND_MEMORY="${FRONTEND_MEMORY:-512Mi}"
FRONTEND_TIMEOUT="${FRONTEND_TIMEOUT:-900s}"

fail() {
  printf 'ERROR: %s\n' "$*" >&2
  exit 1
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || fail "Required command not found: $1"
}

dotenv_value() {
  local key="$1"
  local file="$2"
  local line value

  line="$(grep -E "^[[:space:]]*${key}=" "$file" | tail -n 1 || true)"
  [ -n "$line" ] || return 0
  value="${line#*=}"
  value="${value%$'\r'}"
  if [[ "$value" == \"*\" && "$value" == *\" ]]; then
    value="${value:1:${#value}-2}"
  elif [[ "$value" == \'*\' && "$value" == *\' ]]; then
    value="${value:1:${#value}-2}"
  fi
  printf '%s' "$value"
}

for command_name in curl docker gcloud git jq; do
  require_command "$command_name"
done

docker info >/dev/null 2>&1 || fail "Docker is not running"
gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)' >/dev/null \
  || fail "Cannot access Google Cloud project $PROJECT_ID"
gcloud artifacts repositories describe gcr.io \
  --project "$PROJECT_ID" \
  --location us \
  --format='value(name)' >/dev/null \
  || fail "The Artifact Registry gcr.io compatibility repository is unavailable"

if [ -z "${GOOGLE_MAPS_PLATFORM_KEY:-}" ] && [ -f .env ]; then
  GOOGLE_MAPS_PLATFORM_KEY="$(dotenv_value GOOGLE_MAPS_PLATFORM_KEY .env)"
fi

if [ -z "${GOOGLE_MAPS_PLATFORM_KEY:-}" ]; then
  printf 'WARNING: GOOGLE_MAPS_PLATFORM_KEY is unset; map features will be disabled.\n' >&2
fi

printf 'Project:  %s\n' "$PROJECT_ID"
printf 'Region:   %s\n' "$REGION"
printf 'Image tag: %s\n' "$IMAGE_TAG"

printf '\nBuilding and pushing backend image...\n'
docker build --platform linux/amd64 -t "$BACKEND_IMAGE" ./backend
docker push "$BACKEND_IMAGE"

printf '\nDeploying backend service...\n'
gcloud run deploy "$BACKEND_SERVICE" \
  --project "$PROJECT_ID" \
  --image "$BACKEND_IMAGE" \
  --region "$REGION" \
  --platform managed \
  --allow-unauthenticated \
  --port 8080 \
  --cpu "$BACKEND_CPU" \
  --memory "$BACKEND_MEMORY" \
  --timeout "$BACKEND_TIMEOUT" \
  --max-instances "$BACKEND_MAX_INSTANCES" \
  --quiet

BACKEND_URL="$(gcloud run services describe "$BACKEND_SERVICE" \
  --project "$PROJECT_ID" \
  --region "$REGION" \
  --format='value(status.url)')"
[ -n "$BACKEND_URL" ] || fail "Cloud Run did not return a backend URL"
curl --fail --silent --show-error --retry 12 --retry-delay 2 --retry-all-errors \
  "${BACKEND_URL}/health" | jq -e '.status == "ok"' >/dev/null

printf '\nBuilding and pushing frontend image...\n'
docker build --platform linux/amd64 -t "$FRONTEND_IMAGE" .
docker push "$FRONTEND_IMAGE"

printf '\nDeploying frontend service...\n'
gcloud run deploy "$FRONTEND_SERVICE" \
  --project "$PROJECT_ID" \
  --image "$FRONTEND_IMAGE" \
  --region "$REGION" \
  --platform managed \
  --allow-unauthenticated \
  --port 8080 \
  --memory "$FRONTEND_MEMORY" \
  --timeout "$FRONTEND_TIMEOUT" \
  --set-env-vars "^::^BACKEND_URL=${BACKEND_URL}::GOOGLE_MAPS_PLATFORM_KEY=${GOOGLE_MAPS_PLATFORM_KEY:-}" \
  --quiet

FRONTEND_URL="$(gcloud run services describe "$FRONTEND_SERVICE" \
  --project "$PROJECT_ID" \
  --region "$REGION" \
  --format='value(status.url)')"
[ -n "$FRONTEND_URL" ] || fail "Cloud Run did not return a frontend URL"

curl --fail --silent --show-error --retry 12 --retry-delay 2 --retry-all-errors \
  "${FRONTEND_URL}/health" | jq -e '.status == "ok"' >/dev/null
curl --fail --silent --show-error --retry 12 --retry-delay 2 --retry-all-errors \
  "${FRONTEND_URL}/api/v1/health" | jq -e '.status == "ok"' >/dev/null

printf '\nDeployment verified.\n'
printf 'Frontend: %s\n' "$FRONTEND_URL"
printf 'Backend:  %s\n' "$BACKEND_URL"
printf 'Images:   %s\n' "$IMAGE_TAG"
