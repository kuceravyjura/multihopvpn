# Runbook 17: certificates (role `certs`)

**What:** one public TLS certificate per server, from code (ADR 0013 step 2). It serves the 3x-ui
panel and subscriptions, and on the exit also AdGuard (DNS-over-TLS/-QUIC) and the decoy site
(nginx, which also carries DNS-over-HTTPS). One ACME client per server: acme.sh, pinned in
`roles/certs/defaults/main.yml` (version + SHA-256, like 3x-ui).

| Mode | Set by | Issued for | Lifetime |
|---|---|---|---|
| `domain` | `certs_domain: <name>` (its A record points at the server) | the name | 90 days, renewed at 60 |
| `ip` | default when there is no domain | the server's public address (`xui_public_address`) | ~6 days (Let's Encrypt's short-lived profile), renewed every few days |
| `selfsigned` | `certs_mode: selfsigned` (the lab) | the domain if set, else the address | 825 days; no public authority issues for a private address |

Files: `/etc/homelab/tls/fullchain.pem` and `privkey.pem` (`group_vars/all/certs.yml`; Server 1
keeps the installer's `/root/cert/ip/`). acme.sh keeps its own copy in `/root/.acme.sh/<name>_ecc/`.

**Who has it:** Server 1 (IP, adopted 2026: was issued by the 3x-ui installer's acme.sh), the
lab (self-signed). **Server 2 is not under the role:** its domain certificate comes from certbot
(nginx plugin) with the 2026-11-22 deploy hook; it moves to the role in a planned change later.

## Issuing and renewing

- Issuing listens on port 80 itself (acme.sh standalone, `socat`). Port 80 must be open in the
  firewall. Where the decoy site's nginx holds port 80, nginx stops for those seconds
  (`--pre-hook` / `--post-hook`).
- Renewal: acme.sh's own cron line (a random minute after midnight, server time). After a renewal
  acme.sh copies the files into place and runs `/usr/local/sbin/homelab-cert-reload`: nginx
  reloads at once; x-ui (and with it Xray) and AdGuard restart at **04:30 the next night**
  (a transient timer `homelab-cert-reload.timer`), because restarting x-ui cuts users off for a
  few seconds (postmortem 2026-11-22). A renewal comes days before expiry, so the delay is safe.
- A first certificate during a build: the readers restart at once (nobody is connected yet).

## Checks

What is **served**, not what is on disk (the 2026-11-22 lesson):
```bash
echo | openssl s_client -connect <address>:<port> [-servername <domain>] 2>/dev/null | openssl x509 -noout -subject -ext subjectAltName -enddate
```
Ports: panel (6902 / 6903 here), and on the exit 443 (decoy), 853 (DoT), 3452 (DoH). On the
server: `acme.sh --list --home /root/.acme.sh`, `crontab -l`, `systemctl list-timers homelab-cert-reload.timer`,
`journalctl -t homelab-cert`. Monitoring warns before expiry (`cert="shortlived"` probes: under
1.5 days left; runbook 07).

## Adopting a server that already has acme.sh

As done for Server 1: set `certs_enabled: true` and, if the files live elsewhere, `certs_fullchain`
/ `certs_key` to the existing paths. The role then changes two things: it writes the reload script,
and points acme.sh's after-renewal command at it (`--install-cert`, which also runs it once: one
x-ui restart at 04:30 the next night). The certificate itself is not reissued.

## A server whose AdGuard predates the role

AdGuard owns its config after the first start. Where the role is on, the AdGuard role rewrites
`certificate_path` / `private_key_path` in the existing config (AdGuard stopped meanwhile, since it
writes the file back from memory).
