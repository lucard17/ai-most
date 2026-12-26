#!/usr/bin/env bash
# Build the plugin bundle: server binaries (linux amd64 + arm64) + webapp + manifest -> dist/ai-most.tar.gz.
# Run: ./build.sh [GOARCH...]   (needs `go` on PATH; the tests run first)
set -euo pipefail
cd "$(dirname "$0")"
if [ $# -gt 0 ]; then arches=("$@"); else arches=(amd64 arm64); fi
(cd server && go test ./... >/dev/null)
for a in "${arches[@]}"; do
  (cd server && CGO_ENABLED=0 GOOS=linux GOARCH="$a" go build -trimpath -o "dist/plugin-linux-$a" .)
done
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/ai-most/server/dist" "$stage/ai-most/webapp" dist
cp plugin.json "$stage/ai-most/"
cp webapp/main.js "$stage/ai-most/webapp/"
for a in "${arches[@]}"; do cp "server/dist/plugin-linux-$a" "$stage/ai-most/server/dist/"; done
rm -f dist/ai-most.tar.gz
tar -C "$stage" -czf dist/ai-most.tar.gz ai-most   # a tar entry for every directory: Mattermost extracts without MkdirAll
echo "$PWD/dist/ai-most.tar.gz"
