#!/usr/bin/env bash
# Start the disposable Mattermost and create the test world: team `it`, people `owner` (admin), `colleague`, `outsider`,
# bots `deployer`, `devops`, `review`, `relay`, public channel `agents` with everyone in it, and the edge (edge-up.sh); tokens go to tests/integration/it.env (gitignored), read by the integration tests.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
port=${AIMOST_IT_PORT:-8067}
dc() { docker compose -f "$here/compose.yaml" "$@"; }
dc up -d --wait --wait-timeout 180
mm() { dc exec -T app mmctl --local "$@"; }
for u in owner colleague outsider; do
  mm user create --email "$u@example.test" --username "$u" --password "Passw0rd-it-$u" $([ "$u" = owner ] && echo --system-admin) >/dev/null
done
mm team create --name it --display-name IT >/dev/null
mm team users add it owner colleague outsider
tok() { mm token generate "$1" it --json | sed -nE 's/.*"token": *"([^"]+)".*/\1/p'; }
{
  echo "AIMOST_IT_URL=http://127.0.0.1:$port"
  echo "AIMOST_IT_TEAM=it"
  for u in owner colleague outsider; do echo "AIMOST_IT_TOKEN_$(echo $u | tr a-z A-Z)=$(tok $u)"; done
  # bots: mmctl cannot create them in local mode — REST with the admin's token
  admin=$(tok owner); url="http://127.0.0.1:$port/api/v4"
  rest() { curl -sf -H "Authorization: Bearer $admin" -H 'Content-Type: application/json' "$@"; }
  team_id=$(rest "$url/teams/name/it" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
  for b in deployer devops review relay; do
    bid=$(rest -X POST "$url/bots" -d "{\"username\":\"$b\",\"display_name\":\"$b\",\"description\":\"test bot $b\"}" \
          | python3 -c 'import json,sys; print(json.load(sys.stdin)["user_id"])')
    rest -X POST "$url/teams/$team_id/members" -d "{\"team_id\":\"$team_id\",\"user_id\":\"$bid\"}" >/dev/null
    btok=$(rest -X POST "$url/users/$bid/tokens" -d '{"description":"it"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
    echo "AIMOST_IT_BOT_$(echo $b | tr a-z A-Z)=$btok"
    echo "AIMOST_IT_BOT_ID_$(echo $b | tr a-z A-Z)=$bid"
    bots="${bots:-} $bid"
  done
  # admin relay world: the admin role's bot (a bot is the requester; the edge account itself is made human by
  # edge-up.sh) and its private log channel. Safe on re-runs: reuse what exists.
  aid=$(rest "$url/users/username/itadmin" 2>/dev/null \
        | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' 2>/dev/null || true)
  if [ -z "$aid" ]; then
    aid=$(rest -X POST "$url/bots" -d '{"username":"itadmin","display_name":"it admin","description":"admin relay test"}' \
          | python3 -c 'import json,sys; print(json.load(sys.stdin)["user_id"])')
    rest -X POST "$url/teams/$team_id/members" -d "{\"team_id\":\"$team_id\",\"user_id\":\"$aid\"}" >/dev/null
  fi
  atok=$(rest -X POST "$url/users/$aid/tokens" -d '{"description":"it-admin"}' \
         | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
  echo "AIMOST_IT_ADMIN_BOT_ID=$aid"
  echo "AIMOST_IT_ADMIN_BOT_TOKEN=$atok"
  log=$(rest -X POST "$url/channels" -d "{\"team_id\":\"$team_id\",\"name\":\"admin-log\",\"display_name\":\"admin log\",\"type\":\"P\"}" \
        | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])' 2>/dev/null \
        || rest "$url/teams/$team_id/channels/admin-log" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
  echo "AIMOST_IT_ADMIN_CHANNEL=$log"
  rest -X POST "$url/channels/$log/members" -d "{\"user_id\":\"$aid\"}" >/dev/null 2>&1 || true
  ch=$(rest -X POST "$url/channels" -d "{\"team_id\":\"$team_id\",\"name\":\"agents\",\"display_name\":\"agents\",\"type\":\"O\"}" \
       | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
  for u in owner colleague outsider; do
    uid=$(rest "$url/users/username/$u" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
    echo "AIMOST_IT_USER_ID_$(echo $u | tr a-z A-Z)=$uid"
    rest -X POST "$url/channels/$ch/members" -d "{\"user_id\":\"$uid\"}" >/dev/null
  done
  for bid in $bots; do rest -X POST "$url/channels/$ch/members" -d "{\"user_id\":\"$bid\"}" >/dev/null; done
  echo "AIMOST_IT_CHANNEL_AGENTS=$ch"
  echo "AIMOST_IT_TEAM_ID=$team_id"
} > "$here/it.env"
chmod 600 "$here/it.env"
"$here/edge-up.sh"
grep -c '=' "$here/it.env" | xargs echo "it.env lines:"
