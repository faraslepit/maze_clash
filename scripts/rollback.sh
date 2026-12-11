#!/usr/bin/env bash
set -euo pipefail

export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"

if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: $0 <staging|production> [target_tag]" >&2
    exit 2
fi

ENV_NAME="$1"
TARGET_TAG="${2:-}"

case "$ENV_NAME" in
    staging|production) ;;
    *)
        echo "Error: environment must be 'staging' or 'production', got '$ENV_NAME'" >&2
        exit 2
        ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_CONFIG_DIR="${DEPLOY_CONFIG_DIR:-$HOME/.config/maze-clash}"
RELEASES_LOG="${DEPLOY_CONFIG_DIR}/releases-${ENV_NAME}.log"

if [[ -z "$TARGET_TAG" ]]; then
    if [[ ! -f "$RELEASES_LOG" ]]; then
        echo "Error: release history log not found: $RELEASES_LOG" >&2
        exit 1
    fi

    TARGET_TAG="$(python3 - "$RELEASES_LOG" <<'PYEOF'
import sys
from pathlib import Path

lines = [line.strip() for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if line.strip()]
if not lines:
    raise SystemExit(1)

tags = [line.split()[-1] for line in lines]
current_tag = tags[-1]
for tag in reversed(tags[:-1]):
    if tag != current_tag:
        print(tag)
        raise SystemExit(0)

raise SystemExit(2)
PYEOF
)" || {
        echo "Error: could not find a previous distinct release tag in $RELEASES_LOG" >&2
        exit 1
    }
fi

for image in "maze-clash-backend:${TARGET_TAG}" "maze-clash-nginx:${TARGET_TAG}"; do
    if ! docker image inspect "$image" >/dev/null 2>&1; then
        echo "Error: rollback target image does not exist locally: $image" >&2
        exit 1
    fi
done

echo "Rolling back ${ENV_NAME} to tag ${TARGET_TAG}..."
exec "$SCRIPT_DIR/deploy.sh" "$ENV_NAME" "$TARGET_TAG"
