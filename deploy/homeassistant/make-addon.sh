#!/bin/sh
# Builds a ready-to-copy add-on folder: ./build/mailstar
# Then copy build/mailstar to /addons/mailstar on Home Assistant (Samba or SSH add-on).
set -e
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
out="$root/build/mailstar"
rm -rf "$out"
mkdir -p "$out/src"
cp "$here/config.yaml" "$here/Dockerfile" "$here/run.sh" "$out/"
cp -r "$root/mailstar" "$root/pyproject.toml" "$root/README.md" "$out/src/"
find "$out" -name __pycache__ -prune -exec rm -rf {} +
echo "add-on folder ready: $out"
