#!/usr/bin/env bash
# A real client through the freshly built lab chain (runbook 15): Xray (the binary from vm-entry)
# with the test user's VLESS link and WireGuard config, each fetching a relayed site
# (telegram.org) and a direct one (Cloudflare's trace). Passes when all four answer and the exit's
# relay inbound counted traffic. Prints no keys, links or addresses beyond the lab's own.
#   lab-client-test.sh <folder with vless.txt and wg.conf>      (needs ssh as ops to both lab VMs)
set -uo pipefail
D=${1:?folder with the test user files}
HERE=$(cd "$(dirname "$0")" && pwd)
ENTRY=192.168.0.71 EXIT=192.168.0.72
W=$(mktemp -d); X=""; trap '[ -n "$X" ] && kill $X 2>/dev/null; rm -rf "$W"' EXIT
o="-n -o BatchMode=yes -o ConnectTimeout=10"

relay_bytes() {   # down bytes of the exit's relay inbound, from its panel API (token read on the VM)
  ssh $o ops@$EXIT 'sudo python3 - <<PY
import json, ssl, urllib.request
p = json.load(open("/root/.homelab/xui-panel.json"))
c = ssl.create_default_context(); c.check_hostname = False; c.verify_mode = ssl.CERT_NONE   # loopback
r = urllib.request.Request(p["base"] + "/panel/api/inbounds/list", headers={"Authorization": "Bearer " + p["token"]})
print(sum(i["down"] for i in json.load(urllib.request.urlopen(r, context=c))["obj"] if i["port"] == 1111))
PY'
}

scp -q -o BatchMode=yes ops@$ENTRY:/usr/local/x-ui/bin/xray-linux-amd64 "$W/xray" || { echo "FAIL: cannot copy xray from vm-entry"; exit 1; }
python3 "$HERE/lab-client-config.py" "$D" "$W/client.json" && chmod 600 "$W/client.json"
"$W/xray" run -c "$W/client.json" > "$W/log" 2>&1 & X=$!
for i in $(seq 30); do ss -tln | grep -q 127.0.0.1:1081 && break; sleep 0.5; done

before=$(relay_bytes); fail=0
for p in 1080:vless 1081:wireguard; do
  for u in https://telegram.org/ https://www.cloudflare.com/cdn-cgi/trace; do
    code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 25 --socks5-hostname 127.0.0.1:${p%%:*} -A "Mozilla/5.0" "$u")
    echo "client over ${p#*:}: $u -> $code"
    [ "$code" = 200 ] || fail=1
  done
done
# Subscription (ADR 0015), when the build made one: through the VLESS tunnel it must list the test
# user's link; a malformed token gets the front's 404; without the tunnel the address must not answer at all.
if [ -s "$D/sub.txt" ]; then
  sub=$(head -1 "$D/sub.txt"); uid=$(sed -n 's#^vless://\([^@]*\)@.*#\1#p' "$D/vless.txt")
  body=$(curl -s --max-time 25 --socks5-hostname 127.0.0.1:1080 "$sub")
  if printf '%s' "$body" | base64 -d 2>/dev/null | grep -q "vless://$uid@"; then
    echo "subscription through the tunnel: lists the test user's link"
  else echo "FAIL: subscription through the tunnel: no link for the test user"; fail=1; fi
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 25 --socks5-hostname 127.0.0.1:1080 "${sub%/*}/x")
  echo "subscription, malformed token (front) -> $code"; [ "$code" = 404 ] || fail=1
  if curl -s -o /dev/null --max-time 5 "$sub"; then echo "FAIL: subscription answered outside the tunnel"; fail=1
  else echo "subscription outside the tunnel: no answer (as it should be)"; fi
fi

sleep 12   # Xray reports traffic to the panel about every 10 s
after=$(relay_bytes)
echo "exit relay inbound: +$((after - before)) bytes during the test"
[ "$after" -gt "$before" ] || { echo "FAIL: nothing went through the relay"; fail=1; }
[ $fail = 0 ] && echo "client test: PASSED" || echo "client test: FAILED"
exit $fail
