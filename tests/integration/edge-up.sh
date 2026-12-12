#!/usr/bin/env bash
# Add the edge to a running test world (called by up.sh; safe to run again): account `edge` — a HUMAN system_admin,
# the same rule as in production (Mattermost 12.1 refuses bot sessions that manage bots: no POST /bots, no
# convert_to_bot — so the admin relay would die on the first confirmed create); random keys; the admin relay wired
# for real (`/agent admin` registered through `aimost commands register --create`, EDGE_ADMIN_* in edge.env; a role's
# own bot asks, no admin bot); AIMOST_IT_EDGE_* lines in it.env; then (re)start only the edge container. Mattermost
# data is not touched.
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
# the channel where the edge keeps the agent directory (EDGE_AGENTS_CHANNEL): public, the edge a member
team_id=$(rest "$url/teams/name/it" | py 'd["id"]')
dir_ch=$(rest -X POST "$url/channels" -d "{\"team_id\":\"$team_id\",\"name\":\"directory\",\"display_name\":\"directory\",\"type\":\"O\"}" 2>/dev/null \
         | py 'd["id"]' 2>/dev/null || rest "$url/teams/$team_id/channels/name/directory" | py 'd["id"]')
rest -X POST "$url/channels/$dir_ch/members" -d "{\"user_id\":\"$bid\"}" >/dev/null 2>&1 || true
# register the slash commands the way the docs tell an operator to (the URL key is the only credential of a command)
(cd "$here/../.." && PYTHONPATH=src AIMOST_PLUGINS=admin AIMOST_MM_TOKEN=$admin \
  AIMOST_MM_URL="$(env_get AIMOST_IT_URL)" EDGE_SLASH_SECRET=$slash EDGE_PUBLIC=edge:8767 \
  python3 -m aimost commands register --team it --create >/dev/null 2>&1)
umask 077
cat > "$here/edge.env" <<EOT
EDGE_BOT_TOKEN=$btok
EDGE_MASTER=$master
EDGE_SECRET=$secret
EDGE_SLASH_SECRET=$slash
EDGE_OWNER=owner
EDGE_ADMIN_SECRET=$admin_secret
EDGE_ADMIN_ORIGINS="bot-create=*;bot-rename=*;bot-prefix-rename=*;user-invite=colleague;posts-delete=owner|colleague"   # any person may order and rename their own bots (/bot add, /bot rename); only colleague invites a person (never *); owner and colleague ask to delete posts
EDGE_ADMIN_CONFIRMERS=$(env_get AIMOST_IT_USER_ID_OWNER)
EDGE_ADMIN_LOG_CHANNEL=$(env_get AIMOST_IT_ADMIN_CHANNEL)
EDGE_ADMIN_STATE=/edge-data/admin
EDGE_ADMIN_HOLD_S=10
EDGE_INVITE_TTL_H=0.01
EDGE_INVITE_SWEEP_S=2
EDGE_INVITE_OPEN_MAX=20     # a stand is reused: cards of a failed run stay open for 15 minutes
EDGE_INVITE_DAILY_MAX=100
EDGE_AGENTS_CHANNEL=$dir_ch
EDGE_POST_EXPIRE=on
EDGE_POST_EXPIRE_EVERY_H=0  # the stand's pass runs only on `/post expire --now`: it reads every bot's channels
EOT
# it.env is read by every test run: rewrite it in place (it may be a symlink), edge lines replaced, nothing else changed
python3 - "$here/it.env" "$bid" "$master" "$secret" "$slash" "${AIMOST_IT_EDGE_PORT:-8068}" "$btok" "$dir_ch" <<'PY'
import sys
path, bid, master, secret, slash, port, btok, dir_ch = sys.argv[1:]
keep = [ln for ln in open(path).read().splitlines()
        if not ln.startswith("AIMOST_IT_EDGE_") and not ln.startswith("AIMOST_IT_CHANNEL_DIRECTORY=")]
keep += [f"AIMOST_IT_CHANNEL_DIRECTORY={dir_ch}"]
keep += [f"AIMOST_IT_EDGE_URL=http://127.0.0.1:{port}", "AIMOST_IT_EDGE_PUBLIC=edge:8767", f"AIMOST_IT_EDGE_BOT_ID={bid}",
         f"AIMOST_IT_EDGE_TOKEN={btok}", f"AIMOST_IT_EDGE_LOGIN=edge", f"AIMOST_IT_EDGE_MASTER={master}", f"AIMOST_IT_EDGE_SECRET={secret}", f"AIMOST_IT_EDGE_SLASH_SECRET={slash}"]
with open(path, "r+") as f:
    f.seek(0); f.write("\n".join(keep) + "\n"); f.truncate()
PY
mkdir -p "$here/health"        # the /health targets (tests write targets.json); before compose, or Docker makes it root's
dc up -d --no-deps --force-recreate edge >/dev/null 2>&1
for _ in $(seq 50); do curl -sf "http://127.0.0.1:${AIMOST_IT_EDGE_PORT:-8068}/version" >/dev/null && break; sleep 0.2; done
curl -sf "http://127.0.0.1:${AIMOST_IT_EDGE_PORT:-8068}/version" | xargs -0 echo "edge up:"
