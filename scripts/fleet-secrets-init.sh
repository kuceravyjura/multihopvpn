#!/usr/bin/env bash
# Once per fleet (ADR 0014 step 4): the fleet's CA keys and the wg-fleet hub's key.
#
#   scripts/fleet-secrets-init.sh
#
# Makes, in RAM (/dev/shm), never on disk unencrypted:
#   - the user CA (signs owners' 8-hour certificates: scripts/fleet-ssh-cert.sh),
#   - the host CA (Ansible signs each host's certificate with it: role ssh_ca),
#   - the hub's WireGuard key (the panel's; kept, so the controller's config never changes).
# Private keys go to group_vars/fleet/vault.yml, encrypted with the repo's vault password; public
# keys to group_vars/fleet/keys.yml. Refuses to replace an existing vault: new CAs would lock
# every host out until the fleet is rebuilt.
set -euo pipefail
cd "$(dirname "$0")/../ansible"
D=inventories/home/group_vars/fleet
[ -e "$D/vault.yml" ] && { echo "$D/vault.yml exists: not replacing the fleet's CA keys"; exit 1; }
VP=()
[ -z "${ANSIBLE_VAULT_PASSWORD_FILE:-}" ] && [ -f ~/.ansible/homelab-vault-pass ] && VP=(--vault-password-file ~/.ansible/homelab-vault-pass)

t=$(mktemp -d /dev/shm/fleet-init.XXXXXX); trap 'rm -rf "$t"' EXIT
umask 077
ssh-keygen -q -t ed25519 -N '' -C fleet-user-ca -f "$t/user_ca"
ssh-keygen -q -t ed25519 -N '' -C fleet-host-ca -f "$t/host_ca"
wg genkey > "$t/hub"; wg pubkey < "$t/hub" > "$t/hub.pub"

python3 - "$t" > "$t/vault.yml" <<'PY'
import sys, yaml
t = sys.argv[1]
class Lit(str): pass
yaml.add_representer(Lit, lambda d, s: d.represent_scalar("tag:yaml.org,2002:str", s, style="|"))
r = lambda f: open(f"{t}/{f}").read()
print("---")
print(yaml.dump({"vault_fleet_user_ca_key": Lit(r("user_ca")),
                 "vault_fleet_host_ca_key": Lit(r("host_ca")),
                 "vault_fleet_hub_wg_key": r("hub").strip()}, sort_keys=False), end="")
PY
ansible-vault encrypt "${VP[@]}" --output "$D/vault.yml" "$t/vault.yml"

umask 022
cat > "$D/keys.yml" <<KEYS
---
# Public halves of the fleet's keys (scripts/fleet-secrets-init.sh; private halves in vault.yml).
fleet_user_ca_public_key: "$(cat "$t/user_ca.pub")"
fleet_host_ca_public_key: "$(cat "$t/host_ca.pub")"
fleet_hub_wg_public_key: "$(cat "$t/hub.pub")"
KEYS
echo "written: $D/vault.yml (encrypted), $D/keys.yml"
