#!/usr/bin/env bash
# First setup inside the CI runner's machine (ADR 0012), as root. Safe to run again.
# Option A (WSL distro, which cannot read Windows files): pipe it in from Windows:
#   wsl -d homelab-ci -u root -- bash -s < scripts/ci-bootstrap.sh
# Other options: copy it over and run it as root.
#
# Installs git and Ansible for the runner user (gha), clones this repository into ~gha/homelab,
# installs the Ansible collections, makes gha's own SSH key (printed: it goes into
# admin_ssh_public_keys) and records the servers' host keys. The vault password is copied in by
# the owner, separately (runbook 16).
set -euo pipefail
U=gha
REPO_URL=https://github.com/kuceravyjura/multihopvpn.git
H=$(getent passwd "$U" | cut -d: -f6)
[ -n "$H" ] || { echo "user $U missing (scripts/New-CiWsl.ps1 creates it)"; exit 1; }

export DEBIAN_FRONTEND=noninteractive
apt-get update -q >/dev/null
apt-get install -y -q --no-install-recommends git pipx python3-venv openssh-client ca-certificates ethtool curl >/dev/null
echo "packages: git $(git --version | cut -d' ' -f3), pipx $(pipx --version)"

# WSL behind the PC's Windows WireGuard tunnel: with segmentation offload on, uploads over ~300 KB
# stall (Ansible uploads its modules: tasks froze for minutes). Off: 1 MB in 1.2 s (2026-11-30).
# The setting is lost when WSL restarts, so a unit sets it at every start.
cat > /etc/systemd/system/homelab-offload-off.service <<'UNIT'
[Unit]
Description=Segmentation offload off on eth0 (WSL uploads through the Windows tunnel stall otherwise)
After=network.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/ethtool -K eth0 tso off gso off

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now homelab-offload-off.service >/dev/null 2>&1
echo "offload: $(ethtool -k eth0 | awk -F': ' '/^tcp-segmentation-offload/{print "tso " $2}')"

as_u() { runuser -u "$U" -- env HOME="$H" PATH="$H/.local/bin:/usr/bin:/bin" "$@"; }

as_u pipx list --short 2>/dev/null | grep -q '^ansible-core ' || as_u pipx install --quiet ansible-core
echo "ansible: $(as_u ansible --version | head -1)"

if [ -d "$H/homelab/.git" ]; then as_u git -C "$H/homelab" pull -q --ff-only; else as_u git clone -q "$REPO_URL" "$H/homelab"; fi
echo "repository: $(as_u git -C "$H/homelab" log --oneline -1)"
as_u bash -c "cd '$H/homelab/ansible' && ansible-galaxy collection install -r requirements.yml >/dev/null" && echo "collections: installed"

install -d -m 700 -o "$U" -g "$U" "$H/.ssh" "$H/.ansible"
[ -f "$H/.ssh/id_ed25519" ] || as_u ssh-keygen -q -t ed25519 -N '' -C "homelab-ci runner" -f "$H/.ssh/id_ed25519"
# The servers' host keys, read over the management tunnel (which authenticates the servers).
# Merged with what is already known; ssh-keyscan's "# host" comment lines are not keys. On
# 2026-11-30 a scan that timed out left only those comments and every CI job failed with "Host
# key verification failed": now a missing server stops the bootstrap.
KH="$H/.ssh/known_hosts"
as_u bash -c "{ cat '$KH' 2>/dev/null; ssh-keyscan -T 10 -t ed25519 10.99.0.11 10.99.0.12 2>/dev/null; } | grep -v '^#' | sort -u > '$KH.new' && mv '$KH.new' '$KH'"
for s in 10.99.0.11 10.99.0.12; do
  as_u ssh-keygen -F "$s" -f "$KH" >/dev/null || { echo "no host key for $s (tunnel down?): fix before using the runner"; exit 1; }
done
echo "known hosts: $(grep -c . "$KH") key(s), both servers present"
echo "vault password file: $([ -s "$H/.ansible/homelab-vault-pass" ] && echo present || echo 'missing (copy it in: runbook 16)')"
echo "runner's public SSH key (for admin_ssh_public_keys):"
cut -d' ' -f1,2 "$H/.ssh/id_ed25519.pub"

# The runner itself (role gha_runner, via ansible/ci.yml, as root with gha's Ansible). Needs the
# vault password (the repository's group_vars include the vault); skipped until it is copied in.
if [ -s "$H/.ansible/homelab-vault-pass" ]; then
  cd "$H/homelab/ansible"
  ANSIBLE_VAULT_PASSWORD_FILE="$H/.ansible/homelab-vault-pass" ANSIBLE_NOCOLOR=1 \
    "$H/.local/bin/ansible-playbook" ci.yml 2>&1 | sed -n '/PLAY RECAP/,$p;/Not registered yet/,/systemctl start/p'
  echo "runner: $(cat "$H/actions-runner/.homelab-version" 2>/dev/null), service $(systemctl is-enabled gha-runner 2>/dev/null)/$(systemctl is-active gha-runner 2>/dev/null), registered: $([ -f "$H/actions-runner/.runner" ] && echo yes || echo no)"
fi
