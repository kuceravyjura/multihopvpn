#!/usr/bin/env bash
# Once per controller (ADR 0014 step 4): this WSL joins wg-fleet as a spoke of the panel, and its
# SSH client trusts the fleet's host CA. Asks for sudo (the tunnel needs root).
#
#   scripts/fleet-controller.sh
#
# The controller's private key is made here and never leaves this machine; its public key goes
# to group_vars/fleet/controller.yml (commit it). Run again any time: it changes only what differs.
set -euo pipefail
cd "$(dirname "$0")/../ansible"
D=inventories/home/group_vars/fleet
[ -f "$D/keys.yml" ] || { echo "run scripts/fleet-secrets-init.sh first"; exit 1; }

eval "$(python3 - "$D" <<'PY'
import sys, yaml
d = sys.argv[1]
keys = yaml.safe_load(open(f"{d}/keys.yml"))
main = yaml.safe_load(open(f"{d}/main.yml"))
inv = yaml.safe_load(open("inventories/home/hosts.yml"))
panel = next(iter(inv["all"]["children"]["fleet"]["children"]["fleet_panel"]["hosts"].values()))
tun = yaml.safe_load(open("roles/fleet_tunnel/defaults/main.yml"))
for k, v in {"HUB_KEY": keys["fleet_hub_wg_public_key"], "HOST_CA": keys["fleet_host_ca_public_key"],
             "HUB_ADDR": panel["fleet_address"], "HUB_WG": panel["fleet_wg_ip"],
             "PORT": main["fleet_wg_port"], "PREFIX": main["fleet_wg_prefix"],
             "ME": tun["fleet_controller_wg_ip"]}.items():
    print(f"{k}='{v}'")
PY
)"
IF=wg-fleet
sudo sh -c "umask 077; [ -s /etc/wireguard/$IF.key ] || wg genkey > /etc/wireguard/$IF.key"
PUB=$(sudo cat /etc/wireguard/$IF.key | wg pubkey)

CONF="# Managed by scripts/fleet-controller.sh. wg-fleet: this controller is a spoke of the panel.
[Interface]
Address = $ME/$PREFIX
PostUp = wg set %i private-key /etc/wireguard/$IF.key

[Peer]
# the panel (hub); the other nodes are reached by SSH ProxyJump through it
PublicKey = $HUB_KEY
AllowedIPs = $HUB_WG/32
Endpoint = $HUB_ADDR:$PORT
PersistentKeepalive = 25"
if [ "$(sudo cat /etc/wireguard/$IF.conf 2>/dev/null)" != "$CONF" ]; then
  printf '%s\n' "$CONF" | sudo tee /etc/wireguard/$IF.conf >/dev/null
  sudo chmod 600 /etc/wireguard/$IF.conf
  sudo systemctl enable -q wg-quick@$IF
  sudo systemctl restart wg-quick@$IF
  echo "wg-fleet: config written, interface (re)started"
else
  sudo systemctl enable -q --now wg-quick@$IF
  echo "wg-fleet: unchanged"
fi

cat > "$D/controller.yml" <<C
---
# The controller's wg-fleet public key (scripts/fleet-controller.sh). Its private key never left it.
fleet_controller_wg_public_key: "$PUB"
C

# The host CA vouches for every fleet host on its wg-fleet address: no per-host known_hosts lines,
# nothing to remove after a rebuild.
PAT="${HUB_WG%.*}.*"
LINE="@cert-authority $PAT $HOST_CA"
mkdir -p ~/.ssh; touch ~/.ssh/known_hosts
if ! grep -qxF "$LINE" ~/.ssh/known_hosts; then
  grep -v "^@cert-authority $PAT " ~/.ssh/known_hosts > ~/.ssh/known_hosts.tmp || true
  echo "$LINE" >> ~/.ssh/known_hosts.tmp && mv ~/.ssh/known_hosts.tmp ~/.ssh/known_hosts
  echo "known_hosts: trusts the fleet host CA for $PAT"
fi
echo "controller public key: $PUB (in $D/controller.yml)"
