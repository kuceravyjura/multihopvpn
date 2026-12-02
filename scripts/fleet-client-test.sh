#!/usr/bin/env bash
# A real client through the fleet (ADR 0014), from the test user's subscription only.
#
#   scripts/fleet-client-test.sh [panel address] [requests]
#
# On the panel host (as ops, with sudo): reads the test user's subscription from the panel, turns
# its vless:// link into an Xray client (the node image's own Xray) on 127.0.0.1:10808, sends
# requests through it, then removes the client. Prints "fleet client test: PASSED" or "FAILED".
set -euo pipefail
PANEL=${1:-10.98.0.1}   # the panel over wg-fleet
N=${2:-5}
IMAGE=$(awk '/^remnawave_node_image:/ {print $2}' "$(dirname "$0")/../ansible/roles/remnawave_node/defaults/main.yml")

# The script below runs on the panel; its stdin is this heredoc, so ssh gets no -n here.
ssh "ops@$PANEL" "sudo bash -s -- '$IMAGE' '$N'" <<'REMOTE'
set -euo pipefail
IMAGE=$1; N=$2
SUB=$(tr -d '\n' < /root/.homelab/remnawave-test-user)
curl -s -H "X-Forwarded-For: 127.0.0.1" -H "X-Forwarded-Proto: https" -H "User-Agent: v2rayN/7.0" \
     "http://127.0.0.1:3000/api/sub/$SUB" > /tmp/fleet-test.sub
L=$(base64 -d /tmp/fleet-test.sub 2>/dev/null || cat /tmp/fleet-test.sub); rm -f /tmp/fleet-test.sub
echo "links in the subscription: $(echo "$L" | grep -c '^vless://')"
L=$(echo "$L" | grep -m1 '^vless://'); L=${L%%#*}; L=${L#vless://}
id=${L%%@*}; rest=${L#*@}; hp=${rest%%\?*}; q=${rest#*\?}; host=${hp%:*}; port=${hp##*:}
p() { echo "$q" | tr '&' '\n' | sed -n "s/^$1=//p"; }
umask 077
jq -n --arg id "$id" --arg host "$host" --argjson port "$port" --arg flow "$(p flow)" --arg sni "$(p sni)" \
      --arg fp "$(p fp)" --arg pbk "$(p pbk)" --arg sid "$(p sid)" '{
  log: {loglevel: "warning"},
  inbounds: [{listen: "127.0.0.1", port: 10808, protocol: "socks", settings: {udp: true}}],
  outbounds: [{protocol: "vless",
    settings: {vnext: [{address: $host, port: $port, users: [{id: $id, encryption: "none", flow: $flow}]}]},
    streamSettings: {network: "tcp", security: "reality",
      realitySettings: {serverName: $sni, fingerprint: $fp, publicKey: $pbk, shortId: $sid}}}]}' > /root/fleet-client.json
docker rm -f fleet-client >/dev/null 2>&1 || true
docker pull -q "$IMAGE" >/dev/null
docker run -d --name fleet-client --network host -v /root/fleet-client.json:/c.json:ro --entrypoint xray "$IMAGE" run -c /c.json >/dev/null
sleep 3
ok=0
for i in $(seq "$N"); do
  r=$(curl -s -o /dev/null -m 10 -w "%{http_code} %{time_total}" --socks5-hostname 127.0.0.1:10808 https://www.google.com/generate_204 || true)
  echo "  request $i: $r"; [ "${r%% *}" = 204 ] && ok=$((ok + 1)); sleep 1
done
docker rm -f fleet-client >/dev/null; rm -f /root/fleet-client.json
echo "$ok/$N through the chain via $host:$port"
[ "$ok" = "$N" ] && echo "fleet client test: PASSED" || { echo "fleet client test: FAILED"; exit 1; }
REMOTE
