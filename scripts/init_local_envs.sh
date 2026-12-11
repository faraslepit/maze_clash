#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DEPLOY_CONFIG_DIR="${DEPLOY_CONFIG_DIR:-$HOME/.config/maze-clash}"

mkdir -p "$DEPLOY_CONFIG_DIR"
chmod 700 "$DEPLOY_CONFIG_DIR"

generate_env_file() {
    local env_name="$1"
    local template_file="$ROOT_DIR/infra/deploy/${env_name}.env.example"
    local target_file="$DEPLOY_CONFIG_DIR/${env_name}.env"

    if [[ ! -f "$template_file" ]]; then
        echo "Error: template not found: $template_file" >&2
        exit 1
    fi

    if [[ -f "$target_file" ]]; then
        echo "Already exists, skipped: $target_file"
        return 0
    fi

    python3 - "$env_name" "$template_file" "$target_file" <<'PYEOF'
import secrets
import sys
from pathlib import Path

env_name, template_path, target_path = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
prefix = "STAGING" if env_name == "staging" else "PROD"

db_password = secrets.token_hex(16)
jwt_secret = secrets.token_hex(32)
admin_username = f"admin_{env_name}"
admin_password = f"Adm_{secrets.token_hex(12)}!"

content = template_path.read_text(encoding="utf-8")
replacements = {
    f"CHANGE_ME_{prefix}_DB_PASSWORD": db_password,
    f"CHANGE_ME_{prefix}_JWT_SECRET_KEY": jwt_secret,
    f"CHANGE_ME_{prefix}_ADMIN_USERNAME": admin_username,
    f"CHANGE_ME_{prefix}_ADMIN_PASSWORD": admin_password,
}
for placeholder, value in replacements.items():
    content = content.replace(placeholder, value)

target_path.write_text(content, encoding="utf-8")
PYEOF
    chmod 600 "$target_file"
    echo "Created config (mode 600): $target_file"
}

generate_env_file "staging"
generate_env_file "production"
