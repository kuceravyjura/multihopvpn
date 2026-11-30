#!/usr/bin/env bash
# First steps on a freshly installed Debian lab VM (runbook 03): name, fixed address, root SSH key.
# Run as root (through `su` from the installer's user, who already has your key):
#   bash lab-vm-init.sh <hostname> <address> <key-owner>
#   e.g. bash lab-vm-init.sh vm-entry 192.168.0.71 tester
# Then the VM reboots onto the fixed address; root logs in with the key only.
set -euo pipefail
H=${1:?hostname} IP=${2:?address} OWNER=${3:?user whose authorized_keys root gets}
GW=192.168.0.1
IF=$(ip -o link | awk -F': ' '$2 != "lo" {print $2; exit}')
echo "interface $IF -> $IP/24, hostname $H"

old=$(hostname)
hostnamectl set-hostname "$H"
sed -i "s/\b$old\b/$H/g" /etc/hosts

printf 'auto %s\niface %s inet static\n    address %s/24\n    gateway %s\n    dns-nameservers 1.1.1.1 9.9.9.9\n' \
  "$IF" "$IF" "$IP" "$GW" > "/etc/network/interfaces.d/$IF"
sed -i "/^allow-hotplug $IF/,/^iface $IF inet dhcp/d" /etc/network/interfaces
# Debian 13: dns-nameservers only works with the resolvconf package; the installer's DHCP client
# (dhcpcd) leaves resolv.conf empty once the interface is static. Write it directly.
printf 'nameserver 1.1.1.1\nnameserver 9.9.9.9\n' > /etc/resolv.conf

install -d -m 700 /root/.ssh
install -m 600 "/home/$OWNER/.ssh/authorized_keys" /root/.ssh/authorized_keys

echo "done; rebooting onto $IP"
systemctl reboot
