#!/usr/bin/env bash
# One command from two fresh Debian 13 servers to a working two-hop VPN (ADR 0013, README).
#
#   scripts/new-homelab.sh <name> --entry <ip> --exit <ip> [--domain <domain>] [--key <public key file>]
#                          [--yes] [--selfsigned]
#
#   <name>        a short name for this setup (inventories/<name>/, ~/.ansible/<name>-vault-pass)
#   --entry/exit  the servers' public addresses; root must log in with your key (as most VPS
#                 providers set up); both run Debian 13
#   --domain      optional: entry.<domain> and exit.<domain> must already point at them;
#                 without it, certificates are issued for the addresses
#   --key         the public key the servers' admin user gets (default ~/.ssh/id_ed25519.pub)
#   --yes         accept the servers' SSH host keys without asking (only on a network you trust)
#   --selfsigned  the lab: private addresses get self-signed certificates
#
# Needs: Linux or WSL with ansible-core (pip install ansible-core), ssh. Safe to run again: it
# keeps the inventory and secrets it made and continues the build.
set -euo pipefail

usage() { sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
[ $# -ge 1 ] || usage
NAME=$1; shift
ENTRY="" EXIT="" DOMAIN="" KEY="$HOME/.ssh/id_ed25519.pub" YES=0 SELF=false
while [ $# -gt 0 ]; do
  case $1 in
    --entry) ENTRY=$2; shift 2 ;;
    --exit) EXIT=$2; shift 2 ;;
    --domain) DOMAIN=$2; shift 2 ;;
    --key) KEY=$2; shift 2 ;;
    --yes) YES=1; shift ;;
    --selfsigned) SELF=true; shift ;;
    *) usage ;;
  esac
done
[ -n "$ENTRY" ] && [ -n "$EXIT" ] || usage

cd "$(dirname "$0")/../ansible"
export ANSIBLE_CONFIG="$PWD/ansible.cfg"
# Only this setup's vault: never the owner's (CI proves exactly that).
unset ANSIBLE_VAULT_PASSWORD_FILE
INV="inventories/$NAME/hosts.yml"
VP="$HOME/.ansible/$NAME-vault-pass"
step() { printf '\n==== %s\n' "$*"; }

step "Host keys"
mkdir -p ~/.ssh && touch ~/.ssh/known_hosts
for ip in "$ENTRY" "$EXIT"; do
  if ssh-keygen -F "$ip" > /dev/null; then echo "$ip: known"; continue; fi
  k=$(ssh-keyscan -T 10 -t ed25519 "$ip" 2>/dev/null | grep -v '^#' || true)
  [ -n "$k" ] || { echo "$ip does not answer on SSH (port 22)."; exit 1; }
  echo "$ip: $(echo "$k" | ssh-keygen -lf - | awk '{print $2}')"
  if [ "$YES" != 1 ]; then
    read -r -p "  Same fingerprint as your provider shows for $ip? [y/N] " a
    [ "$a" = y ] || { echo "Stopped."; exit 1; }
  fi
  echo "$k" >> ~/.ssh/known_hosts
done

step "Inventory and vault (inventories/$NAME)"
ansible-galaxy collection install -r requirements.yml > /dev/null
ansible-playbook -i localhost, setup.yml -e "setup_name=$NAME" -e "setup_entry=$ENTRY" -e "setup_exit=$EXIT" \
  -e "setup_domain=$DOMAIN" -e "setup_key_file=$KEY" -e "setup_selfsigned=$SELF"

run() { ansible-playbook -i "$INV" --vault-password-file "$VP" "$@"; }

# A second run as root is harmless; once root's login is closed, the build continues as ops.
if ssh -n -o BatchMode=yes -o ConnectTimeout=10 "root@$ENTRY" true 2> /dev/null; then
  step "Build, as root (a few minutes per server)"
  run site.yml -e ansible_user=root -e ssh_permit_root_login=prohibit-password
fi
step "Build, as ops (closes root's login)"
run site.yml

step "What came out"
run setup-report.yml
echo
echo "Inventory: ansible/$INV    vault password: $VP (back it up)"
echo "Later runs: cd ansible && ansible-playbook -i $INV --vault-password-file $VP site.yml"
