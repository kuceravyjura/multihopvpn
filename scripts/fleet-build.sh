#!/usr/bin/env bash
# One command proves the fleet (ADR 0014 step 5). From the owner's WSL (it drives Hyper-V through
# powershell.exe; the CI runner cannot):
#
#   scripts/fleet-build.sh [--keep]
#
#  1. VMs from zero (homelab-vms/fleet-lab.psd1): panel, 2 entries, 2 exits
#  2. Ansible: bootstrap, the run that closes LAN SSH, then a run that must change nothing
#  3. port scan from the LAN: only 443 on the entries answers
#  4. a client through every entry, from the subscription only
#  5. exit failure: one exit powered off; every entry still gets through
#  6. entry "blocked": one entry destroyed and rebuilt at a new address; the subscription now
#     names the new address, and a client using it gets through
#  7. all VMs removed (unless --keep)
# Stops at the first failed step. Full logs: ~/fleet-logs/build-<time>/; the summary at the end.
set -Eeuo pipefail    # -E: the ERR trap also fires inside functions
KEEP=false; [ "${1:-}" = --keep ] && KEEP=true
R=$(cd "$(dirname "$0")/.." && pwd); A=$R/ansible
export ANSIBLE_CONFIG=$A/ansible.cfg     # ignored from /mnt (world-writable) unless named
[ -n "${ANSIBLE_VAULT_PASSWORD_FILE:-}" ] || export ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible/homelab-vault-pass
LOG=~/fleet-logs/build-$(date +%Y%m%d-%H%M); mkdir -p "$LOG"
LAB=$(wslpath -w "$R/homelab-vms/New-LabFleet.ps1"); FLEET=$(wslpath -w "$R/homelab-vms/fleet-lab.psd1")
PANEL_WG=10.98.0.1
SWAP_HOST=fleet-entry2; SWAP_OLD=192.168.0.84; SWAP_NEW=192.168.0.85; SWAP_WG=10.98.0.12
DOWN_HOST=fleet-exit1; DOWN_WG=10.98.0.21
T0=$(date +%s); SUMMARY=()

ps1() { powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$1" 2>&1 | tr -d '\r'; }
step() { STEP=$1; S0=$(date +%s); echo; echo "== $(date +%T)  $STEP"; }
ok() { local d=$(( $(date +%s) - S0 )); SUMMARY+=("PASS  $STEP  ($((d/60))m$((d%60))s)${1:+  $1}"); echo "   PASS${1:+: $1}"; }
report() {
  local t=$(( $(date +%s) - T0 ))
  { echo; echo "fleet-build $(date +%F) ($((t/60))m$((t%60))s), logs: $LOG"; printf '  %s\n' "${SUMMARY[@]}"; } | tee "$LOG/summary.txt"
}
trap 'SUMMARY+=("FAIL  ${STEP:-start}"); report; echo "fleet-build: FAILED"' ERR

# Run fleet.yml; prints the recap; returns the run's total "changed" count in $CHANGED.
play() {
  local name=$1; shift
  (cd "$A" && ansible-playbook fleet.yml "$@") > "$LOG/$name.log" 2>&1 </dev/null \
    || { grep -E -A8 '^fatal:|FAILED!' "$LOG/$name.log" | head -20; return 1; }
  grep -E '^fleet-\S+\s*:' "$LOG/$name.log" | sed 's/^/   /'
  CHANGED=$(grep -E '^fleet-\S+\s*:' "$LOG/$name.log" | sed 's/.*changed=\([0-9]*\).*/\1/' | awk '{s+=$1} END {print s+0}')
}

# Every TCP port on $1 that answers, from this machine (the LAN side).
open_ports() {
  local p out=""
  for p in 22 80 443 2222 3000 3001 8443 9100; do
    timeout 2 bash -c "</dev/tcp/$1/$p" 2>/dev/null && out="$out $p"
  done
  echo "${out# }"
}
scan() {   # pairs "address:expected open ports"
  local pair addr want have bad=0
  for pair in "$@"; do
    addr=${pair%%=*}; want=${pair#*=}; have=$(open_ports "$addr")
    echo "   $addr open: ${have:-none} (expected: ${want:-none})"
    [ "$have" = "$want" ] || bad=1
  done
  return $bad
}
client() { "$R/scripts/fleet-client-test.sh" "$PANEL_WG" "${1:-5}" | tee -a "$LOG/client.log" | sed 's/^/   /'; [ "${PIPESTATUS[0]}" = 0 ]; }
node_ssh() { ssh -n -o BatchMode=yes -o ConnectTimeout=5 -J "ops@$PANEL_WG" "ops@$1" "${@:2}"; }

step "certificate for ops (8 h)"
to=$(ssh-keygen -L -f ~/.ssh/id_ed25519-cert.pub 2>/dev/null | sed -n 's/.* to \([0-9T:-]*\).*/\1/p' || true)
if [ -z "$to" ] || [ $(( $(date -d "$to" +%s) - $(date +%s) )) -lt 7200 ]; then "$R/scripts/fleet-ssh-cert.sh" | sed 's/^/   /'; fi
ok "valid until $(ssh-keygen -L -f ~/.ssh/id_ed25519-cert.pub | sed -n 's/.* to \([0-9T:-]*\).*/\1/p')"

step "1. VMs from zero"
ps1 "& '$LAB' -Fleet '$FLEET' -Recreate" | grep -E 'up at|refus|did not' | sed 's/^/   /'
ps1 "(Get-VM fleet-* | Where-Object State -eq Running).Count" | grep -qx 5
ok "5 VMs"

step "2a. Ansible: bootstrap (root over the LAN)"
rm -f ~/.ssh/known_hosts.fleet-bootstrap
play boot -e fleet_bootstrap=true; ok
step "2b. Ansible: over wg-fleet (closes LAN SSH)"
play run2; ok "changed=$CHANGED"
step "2c. Ansible: again, nothing to change"
play run3; [ "$CHANGED" = 0 ]; ok "changed=0"

step "3. port scan from the LAN"
scan 192.168.0.80= 192.168.0.81=443 192.168.0.82= 192.168.0.83= $SWAP_OLD=443; ok "443 on the entries only"

step "4. a client through every entry"
client; ok

step "5. exit failure: $DOWN_HOST powered off"
ps1 "Stop-VM -Name $DOWN_HOST -TurnOff -Force" >/dev/null
sleep 30   # the entries' observatory probes every 10 s
client; ok "both entries through the other exit"
ps1 "Start-VM -Name $DOWN_HOST" >/dev/null
for i in $(seq 36); do node_ssh "$DOWN_WG" true 2>/dev/null && break; sleep 5; done
node_ssh "$DOWN_WG" true

step "6. entry blocked: $SWAP_HOST rebuilt at $SWAP_NEW"
ps1 "& '$LAB' -Name $SWAP_HOST -Remove" | sed 's/^/   /'
ps1 "& '$LAB' -Node @{ Name = '$SWAP_HOST'; Ip = '$SWAP_NEW'; MemoryMB = 1024; Cpu = 1 }" | grep -E 'up at' | sed 's/^/   /'
# The replaced host's new address, and bootstrap for it alone (a host var, so tasks it delegates
# to the panel still reach the panel as usual).
OVR=$(mktemp /dev/shm/fleet-swap.XXXXXX.yml)
cat > "$OVR" <<Y
all: {children: {fleet: {children: {fleet_entry: {hosts: {$SWAP_HOST: {fleet_address: $SWAP_NEW, fleet_bootstrap: true}}}}}}}
Y
ssh-keygen -f ~/.ssh/known_hosts.fleet-bootstrap -R "$SWAP_NEW" >/dev/null 2>&1 || true
play swap1 -i "$A/inventories/home/hosts.yml" -i "$OVR"
sed -i 's/, fleet_bootstrap: true//' "$OVR"
play swap2 -i "$A/inventories/home/hosts.yml" -i "$OVR"
rm -f "$OVR"
client
grep -q "$SWAP_NEW:443  5/5" "$LOG/client.log"
# ("! cmd" would never stop the script: set -e ignores negated commands)
if tail -n 4 "$LOG/client.log" | grep -q "$SWAP_OLD"; then echo "   old address still listed"; false; fi
scan 192.168.0.81=443 $SWAP_NEW=443
ok "subscription names $SWAP_NEW, not $SWAP_OLD; client through"

if $KEEP; then
  echo; echo "   --keep: VMs left running; $SWAP_HOST is at $SWAP_NEW, the inventory says $SWAP_OLD"
else
  step "7. remove the VMs"
  ps1 "& '$LAB' -Fleet '$FLEET' -Remove" | sed 's/^/   /'
  ok
fi
trap - ERR
report
echo "fleet-build: PASSED"
