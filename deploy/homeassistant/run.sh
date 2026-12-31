#!/bin/sh
set -e
export HOME=/data
export XDG_STATE_HOME=/data/state
export MAILSTAR_OPTIONS=/data/options.json

option() {
  python3 -c 'import json, os, sys; print(json.load(open(os.environ["MAILSTAR_OPTIONS"])).get(sys.argv[1]) or "")' "$1"
}

CLAUDE_CODE_OAUTH_TOKEN=$(option claude_oauth_token)
ANTHROPIC_API_KEY=$(option anthropic_api_key)
GEMINI_API_KEY=$(option gemini_api_key)
export CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY GEMINI_API_KEY

[ -f /config/rules.md ] || cp /app/mailstar/examples/rules.example.md /config/rules.md

status=0
mailstar doctor || status=$?
if [ "$status" -eq 2 ]; then
  echo "Fix this in the app's Configuration tab, then start it again."
  exit 1
elif [ "$status" -ne 0 ]; then
  echo "doctor found problems; mailstar will keep retrying"
fi
exec mailstar run
