#!/bin/sh
set -e
# /config is this add-on's folder (addon_configs/local_mailstar on the host).
# /data persists between restarts and holds Claude Code's own files.
export HOME=/data
export MAILSTAR_CONFIG=/config/config.toml
export XDG_STATE_HOME=/data/state

TOKEN=$(python3 -c 'import json; print(json.load(open("/data/options.json")).get("claude_oauth_token") or "")')
if [ -n "$TOKEN" ]; then
  export CLAUDE_CODE_OAUTH_TOKEN="$TOKEN"
fi

if [ ! -f "$MAILSTAR_CONFIG" ]; then
  mailstar init
  echo "Edit config.toml, rules.md and the password files in addon_configs/local_mailstar, then restart the add-on."
  exec sleep infinity
fi

mailstar doctor || echo "doctor found problems; mailstar will keep retrying"
exec mailstar run
