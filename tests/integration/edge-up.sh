#!/usr/bin/env bash
# Add the edge to a running test world (called by up.sh; safe to run again): account `edge` — a HUMAN system_admin,
# the same rule as in production (Mattermost 12.1 refuses bot sessions that manage bots: no POST /bots, no
# convert_to_bot — so the admin relay would die on the first confirmed create); random keys; the admin relay wired
# for real (the /admin slash command registered through `aimost commands register --create`, EDGE_ADMIN_* in
# edge.env); AIMOST_IT_EDGE_* lines in it.env; then (re)start only the edge container. Mattermost data is not touched.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
dc() { docker compose -f "$here/compose.yaml" --profile edge "$@"; }
env_get() { sed -n "s/^$1=//p" "$here/it.env"; }
url="$(env_get AIMOST_IT_URL)/api/v4"; admin=$(env_get AIMOST_IT_TOKEN_OWNER)
rest() { curl -sf -H "Authorization: Bearer $admin" -H 'Content-Type: application/json' "$@"; }
py() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }
bid=$(rest "$url/users/username/edge" 2>/dev/null | py 'd["id"]' 2>/dev/null || true)
if [ -z "$bid" ]; then
  dc exec -T app mmctl --local user create --username edge --email edge@example.test \
     --password "$(openssl rand -base64 18)" --email-verified >/dev/null
  bid=$(rest "$url/users/username/edge" | py 'd["id"]')
fi
dc exec -T app mmctl --local roles system_admin edge >/dev/null
btok=$(rest -X POST "$url/users/$bid/tokens" -d '{"description":"it-edge"}' | py 'd["token"]')
rnd() { python3 -c 'import secrets; print(secrets.token_hex(16))'; }
master=$(rnd); secret=$(rnd); slash=$(rnd); admin_secret=$(rnd)
# the edge may read the admin log and see the posts the relay makes there
[ -n "$(env_get AIMOST_IT_ADMIN_CHANNEL)" ] && \
  rest -X POST "$(env_get AIMOST_IT_URL)/api/v4/channels/$(env_get AIMOST_IT_ADMIN_CHANNEL)/members" \
       -d "{\"user_id\":\"$bid\"}" >/dev/null 2>&1 || true
# register the slash commands the way the docs tell an operator to — this also yields the command token the edge checks
cmd_token=$(cd "$here/../.." && PYTHONPATH=src AIMOST_PLUGINS=admin AIMOST_MM_TOKEN=$admin \
  AIMOST_MM_URL="$(env_get AIMOST_IT_URL)" EDGE_SLASH_SECRET=$slash EDGE_PUBLIC=edge:8767 \
  python3 -m aimost commands register --team it --create 2>/dev/null | sed -nE 's/^EDGE_ADMIN_CMD_TOKEN=(.+)$/\1/p')
umask 077
cat > "$here/edge.env" <<EOT
EDGE_BOT_TOKEN=$btok
EDGE_MASTER=$master
EDGE_SECRET=$secret
EDGE_SLASH_SECRET=$slash
EDGE_OWNER=owner
EDGE_ADMIN_SECRET=$admin_secret
EDGE_ADMIN_CMD_TOKEN=$cmd_token
EDGE_ADMIN_REQUESTER=$(env_get AIMOST_IT_ADMIN_BOT_ID)
EDGE_ADMIN_ORIGINS="bot-create=*"                     # any person may order their own bot (/bot add, admin spec)
EDGE_ADMIN_CONFIRMERS=$(env_get AIMOST_IT_USER_ID_OWNER)
EDGE_ADMIN_LOG_CHANNEL=$(env_get AIMOST_IT_ADMIN_CHANNEL)
EDGE_ADMIN_STATE=/edge-data/admin
EDGE_ADMIN_HOLD_S=10
EOT
# it.env is read by every test run: rewrite it in place (it may be a symlink), edge lines replaced, nothing else changed
python3 - "$here/it.env" "$bid" "$master" "$secret" "$slash" "${AIMOST_IT_EDGE_PORT:-8068}" <<'PY'
import sys
path, bid, master, secret, slash, port = sys.argv[1:]
keep = [ln for ln in open(path).read().splitlines() if not ln.startswith("AIMOST_IT_EDGE_")]
keep += [f"AIMOST_IT_EDGE_URL=http://127.0.0.1:{port}", "AIMOST_IT_EDGE_PUBLIC=edge:8767", f"AIMOST_IT_EDGE_BOT_ID={bid}",
         f"AIMOST_IT_EDGE_MASTER={master}", f"AIMOST_IT_EDGE_SECRET={secret}", f"AIMOST_IT_EDGE_SLASH_SECRET={slash}"]
with open(path, "r+") as f:
    f.seek(0); f.write("\n".join(keep) + "\n"); f.truncate()
PY
mkdir -p "$here/health"        # the /health targets (tests write targets.json); before compose, or Docker makes it root's
dc up -d --no-deps --force-recreate edge >/dev/null 2>&1
for _ in $(seq 50); do curl -sf "http://127.0.0.1:${AIMOST_IT_EDGE_PORT:-8068}/version" >/dev/null && break; sleep 0.2; done
curl -sf "http://127.0.0.1:${AIMOST_IT_EDGE_PORT:-8068}/version" | xargs -0 echo "edge up:"
