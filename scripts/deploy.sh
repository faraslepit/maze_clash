#!/usr/bin/env bash
set -euo pipefail

export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"

if [[ $# -ne 2 ]]; then
    echo "Usage: $0 <staging|production> <image_tag>" >&2
    exit 2
fi

ENV_NAME="$1"
IMAGE_TAG="$2"

case "$ENV_NAME" in
    staging)
        COMPOSE_PROJECT="maze-clash-staging"
        ;;
    production)
        COMPOSE_PROJECT="maze-clash-prod"
        ;;
    *)
        echo "Error: environment must be 'staging' or 'production', got '$ENV_NAME'" >&2
        exit 2
        ;;
esac

if [[ -z "$IMAGE_TAG" ]]; then
    echo "Error: image_tag must not be empty" >&2
    exit 2
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DEPLOY_CONFIG_DIR="${DEPLOY_CONFIG_DIR:-$HOME/.config/maze-clash}"
ENV_FILE="${DEPLOY_CONFIG_DIR}/${ENV_NAME}.env"
RELEASES_LOG="${DEPLOY_CONFIG_DIR}/releases-${ENV_NAME}.log"
COMPOSE_FILE="${ROOT_DIR}/docker-compose.deploy.yml"

if [[ ! -f "$ENV_FILE" ]]; then
    echo "Error: missing env file: $ENV_FILE (run scripts/init_local_envs.sh first)" >&2
    exit 1
fi

for image in "maze-clash-backend:${IMAGE_TAG}" "maze-clash-nginx:${IMAGE_TAG}"; do
    if ! docker image inspect "$image" >/dev/null 2>&1; then
        echo "Error: local Docker image not found: $image" >&2
        exit 1
    fi
done

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

: "${HTTP_PORT:?HTTP_PORT must be set in $ENV_FILE}"
: "${BACKEND_METRICS_PORT:?BACKEND_METRICS_PORT must be set in $ENV_FILE}"

export IMAGE_TAG

echo "Deploying ${ENV_NAME} (${COMPOSE_PROJECT}) with IMAGE_TAG=${IMAGE_TAG}..."
docker compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" \
    up -d --no-build --remove-orphans

HEALTH_URL="http://127.0.0.1:${HTTP_PORT}/api/health"
METRICS_URL="http://127.0.0.1:${BACKEND_METRICS_PORT}/metrics"

health_ok=0
for _ in $(seq 1 30); do
    if python3 - "$HEALTH_URL" "$IMAGE_TAG" >/dev/null 2>&1 <<'PYEOF'
import json
import sys
import urllib.request

url, expected_version = sys.argv[1], sys.argv[2]
with urllib.request.urlopen(url, timeout=3) as resp:
    if resp.status != 200:
        raise SystemExit(1)
    payload = json.loads(resp.read().decode("utf-8"))
if payload.get("status") != "ok" or payload.get("version") != expected_version:
    raise SystemExit(1)
PYEOF
    then
        health_ok=1
        break
    fi
    sleep 2
done

if [[ "$health_ok" -ne 1 ]]; then
    echo "Error: healthcheck failed for ${ENV_NAME} at ${HEALTH_URL} (expected version=${IMAGE_TAG})" >&2
    echo "--- Last 50 lines of backend logs (${COMPOSE_PROJECT}) ---" >&2
    docker compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" \
        logs --tail=50 backend >&2 || true
    exit 1
fi

if ! python3 - "$METRICS_URL" >/dev/null 2>&1 <<'PYEOF'
import sys
import urllib.request

with urllib.request.urlopen(sys.argv[1], timeout=5) as resp:
    if resp.status != 200:
        raise SystemExit(1)
    body = resp.read().decode("utf-8")
if "turn_resolution_seconds" not in body:
    raise SystemExit(1)
PYEOF
then
    echo "Error: metrics check failed for ${ENV_NAME} at ${METRICS_URL}" >&2
    docker compose -p "$COMPOSE_PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" \
        logs --tail=50 backend >&2 || true
    exit 1
fi

mkdir -p "$DEPLOY_CONFIG_DIR"
printf '%s %s\n' "$(date -u +"%Y-%m-%dT%H:%M:%SZ")" "$IMAGE_TAG" >> "$RELEASES_LOG"

echo "Deploy succeeded: env=${ENV_NAME} version=${IMAGE_TAG} health=${HEALTH_URL} metrics=${METRICS_URL}"
