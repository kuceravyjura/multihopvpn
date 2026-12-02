#!/usr/bin/env bash
# An SSH certificate for the fleet (ADR 0014 step 4), valid for a working day.
#
#   scripts/fleet-ssh-cert.sh [hours] [key]      default: 8 hours, ~/.ssh/id_ed25519
#
# Signs the key's public half with the fleet's user CA (from the vault, held in RAM for the
# moment it takes) for the login "ops". ssh then offers <key>-cert.pub by itself. When it
# expires, access ends; there is no authorized_keys anywhere to clean up.
set -euo pipefail
H=${1:-8}; KEY=${2:-$HOME/.ssh/id_ed25519}
cd "$(dirname "$0")/../ansible"
VP=()
[ -z "${ANSIBLE_VAULT_PASSWORD_FILE:-}" ] && [ -f ~/.ansible/homelab-vault-pass ] && VP=(--vault-password-file ~/.ansible/homelab-vault-pass)
t=$(mktemp -d /dev/shm/fleet-cert.XXXXXX); trap 'rm -rf "$t"' EXIT
umask 077
ansible-vault view "${VP[@]}" inventories/home/group_vars/fleet/vault.yml \
  | python3 -c 'import sys, yaml; print(yaml.safe_load(sys.stdin)["vault_fleet_user_ca_key"], end="")' > "$t/ca"
ssh-keygen -q -s "$t/ca" -I "$(whoami)@$(hostname)-$(date +%F)" -n ops -V "+${H}h" "$KEY.pub"
ssh-keygen -L -f "$KEY-cert.pub" | sed -n 's/^ *\(Valid: .*\)/\1/p'
