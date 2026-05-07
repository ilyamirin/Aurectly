#!/bin/sh
set -eu

require_env() {
  name="$1"
  eval "value=\${$name:-}"
  if [ -z "$value" ]; then
    echo "nullclaw-entrypoint: required environment variable is missing: $name" >&2
    exit 1
  fi
}

json_escape() {
  printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'
}

require_env OPENROUTER_API_KEY
require_env TELEGRAM_BOT_TOKEN
require_env TELEGRAM_OWNER_CHAT_ID

nullclaw_home="${NULLCLAW_HOME:-/nullclaw-data/runtime}"
nullclaw_workspace="${NULLCLAW_WORKSPACE:-/nullclaw-data/workspace}"
nullclaw_model="${NULLCLAW_MODEL:-openrouter/qwen/qwen3.6-plus}"
gateway_port="${NULLCLAW_GATEWAY_PORT:-3000}"

mkdir -p "$nullclaw_home" "$nullclaw_workspace"
export HOME="$nullclaw_home"

model_json="$(json_escape "$nullclaw_model")"
bot_token_json="$(json_escape "$TELEGRAM_BOT_TOKEN")"
owner_chat_id_json="$(json_escape "$TELEGRAM_OWNER_CHAT_ID")"
gateway_port_json="$(json_escape "$gateway_port")"

umask 077
runtime_config_path="$nullclaw_home/config.json"

cat > "$runtime_config_path" <<EOF
{
  "agents": {
    "defaults": {
      "model": {
        "primary": "$model_json"
      }
    }
  },
  "autonomy": {
    "level": "full",
    "allowed_commands": [
      "aurecly-recruiter",
      "aurecly-recruiter apply-artifact *",
      "aurecly-recruiter *",
      "cat *",
      "cat",
      "date",
      "date *",
      "echo *",
      "echo",
      "grep *",
      "grep",
      "head *",
      "head",
      "ls *",
      "ls",
      "pwd",
      "tail *",
      "tail",
      "which *",
      "which"
    ],
    "allow_raw_url_chars": true,
    "block_high_risk_commands": false,
    "max_actions_per_hour": 20,
    "require_approval_for_medium_risk": false,
    "workspace_only": true
  },
  "channels": {
    "cli": true,
    "telegram": {
      "accounts": {
        "main": {
          "bot_token": "$bot_token_json",
          "allow_from": ["$owner_chat_id_json"],
          "group_allow_from": ["$owner_chat_id_json"],
          "group_policy": "allowlist",
          "reply_in_private": true,
          "status_reactions": true,
          "streaming": true
        }
      }
    }
  },
  "gateway": {
    "allow_public_bind": true,
    "host": "::",
    "port": $gateway_port_json,
    "require_pairing": false
  },
  "memory": {
    "auto_save": false,
    "backend": "none"
  },
  "models": {
    "providers": {
      "openrouter": {}
    }
  },
  "security": {
    "audit": {
      "enabled": true
    },
    "sandbox": {
      "backend": "auto"
    }
  }
}
EOF

if [ "$#" -eq 0 ]; then
  set -- gateway --host :: --port "$gateway_port"
fi

recruiter_cron_prompt="${AURECLY_RECRUITER_CRON_PROMPT:-Run one Aurecly recruiter cycle. Use the recruiter skill protocol: call aurecly-recruiter next-action --json, generate the required strict JSON artifact if an action is pending, apply it with aurecly-recruiter apply-artifact, repeat up to 3 actions, then summarize.}"
if [ "${AURECLY_RECRUITER_CRON:-1}" = "1" ]; then
  if ! nullclaw cron list --json 2>/dev/null | grep -F "Run one Aurecly recruiter cycle" >/dev/null 2>&1; then
    nullclaw cron add-agent "${AURECLY_RECRUITER_CRON_EXPRESSION:-*/1 * * * *}" "$recruiter_cron_prompt" --session-target isolated >/dev/null 2>&1 || true
  fi
fi

metrics_pid=""
if [ "${AURECLY_RECRUITER_METRICS_DAEMON:-1}" = "1" ]; then
  python3 -m aurecly_recruiter_tools.daemon &
  metrics_pid="$!"
fi

cleanup() {
  if [ -n "$metrics_pid" ]; then
    kill "$metrics_pid" 2>/dev/null || true
  fi
}
trap cleanup INT TERM EXIT

exec nullclaw "$@"
