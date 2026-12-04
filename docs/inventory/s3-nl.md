# s3-nl · Server 3 · Netherlands (the hidden exit)

Snapshot: 2026-12-04 evening, from the live server. Unlike Servers 1 and 2, this one was **built
from code** from an empty cloud image (restore drill without database:
[docs/tests/2026-12-04-s3-exit-drill.md](../tests/2026-12-04-s3-exit-drill.md)), so the code is
the full description; this page is the short view.

## Why it exists

Server 2's address has been filtered from Russia since 2026-12-03. Server 3 became Server 1's
relay exit on 2026-12-04. It is **hidden**: only Server 1's relay connects to it. No user
profiles, no probes from Russia, no wg-mgmt peer with Server 1. Server 2 keeps its users abroad and
the users' backup profiles. Design: [ADR 0001 / 0005 amendments](../adr/), roadmap 4.6–4.8.

## System

| | |
|---|---|
| OS | Debian 13 (trixie), cloud kernel 6.12 |
| CPU / RAM | 1 vCPU / 967 MB (about 455 MB used) |
| Swap | zram 484 MB (no swap file) |
| Disk | 20 GB, 7 % used |
| Network | IPv4 and IPv6 (outgoing traffic to sites uses IPv6 where they have it) |
| Virtualisation | KVM |
| Firewall | own nftables table `inet homelab` (IPv4 and IPv6), dead-man switch (disarm after every firewall change) |

## Services

| Service | Notes |
|---|---|
| `x-ui` | 3x-ui 3.11.0 + Xray 26.10.21; starts after wg-mgmt (drop-in, for the reverse-tunnel listeners) |
| `nginx` | 1.26: the decoy site on 443 (the relay's camouflage, self-steal), certificate renewal on 80, DoH for AdGuard |
| `AdGuardHome` | v0.107.71, from the template: Server 1's DNS, reached through the relay (ClientID `srv1-moscow`); answers only allowed clients |
| `prometheus-node-exporter` | wg-mgmt only, systemd units filtered |
| `homelab-xui-exporter` | traffic of the relay and the reverse tunnel, from the panel database |
| `homelab-watcher.timer` | every minute: is Server 2's monitoring alive? Pushes to ntfy if not |
| `homelab-backup.timer` | nightly archive; pulled to the PC daily (`Backup-Vps.ps1`, recovery kit) |
| `wg-quick@wg-mgmt` | peers: the PC (WSL, Windows), Server 2, staging. **Not** Server 1 |
| `systemd-resolved` | stub listener off (drop-in), so AdGuard has port 53 |

## Xray (from code: `group_vars/all/chain.yml`, `xray-exit.json.j2`)

| Inbound | Port | Clients | Notes |
|---|---|---|---|
| `inbound-1111` | 1111/tcp | `rurelay` (Server 1's relay), `reverse-s1-msk` (reverse tunnel only) | VLESS + REALITY + XHTTP, camouflage = own decoy site |
| `inbound-8443` | 8443/tcp | none | VLESS + REALITY + TCP, closed in the firewall; ready for a VLESS client if ever needed |
| `reverse-s1-msk-*` | 19100, 19115, 19116, 19117, 16902 (wg-mgmt address) | – | Server 1's exporters and panel API through the reverse tunnel (roadmap 4.7) |

Outbounds: `direct`, `warp` (IPv4 of inbound-8443 only), `blocked`.

## Ports

| Where | Ports |
|---|---|
| Internet | 80, 443, 1111 tcp; 51900 udp (wg-mgmt) |
| wg-mgmt only | 22, 3000 (AdGuard UI), 6903 (panel), 9100, 9117, 19100, 19115, 19116, 19117, 16902 |

## Logins

Made by the build, kept only on the server (and in its backups): `/root/.homelab/xui-panel.json`,
`/root/.homelab/adguard.json`. Copy them to Bitwarden ("3x-ui Server 3", "AdGuard Home Server 3").
