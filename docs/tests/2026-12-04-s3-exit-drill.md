# Test log: restore drill, a new exit server from code (Server 3)

**Date:** 2026-12-04 · **Target:** `s3-nl` (VPS in the Netherlands, Debian 13.0, kernel
6.12.41+deb13-cloud, 1 vCPU / 967 MB / 20 GB, fresh, only root with the owner's key) · **Roles:** the
whole `site.yml` for an exit (group `xray_exit`) · **Controller:** WSL Ubuntu 24.04 (`vm-ctl`)

**Why now:** Server 2's address has been filtered from Russia since 2026-12-03 (new TCP from Server 1:
~50%, then 0%). Server 3 is to be the new **hidden exit**: only Server 1's relay connects to it, no
user profiles, no probes from Moscow, no wg-mgmt peer with Server 1. Building it is also the restore
drill: a production exit from the code and the vault alone, **without** a database migration (users
stay where they are; the panel gets only the relay's structure).

## Runs

| # | How | Result |
|---|---|---|
| 0 | TCP from Server 1 to the new address before any work | 20/20 on 22: the address is reachable from Moscow |
| 1 | first run: root over the public address (flags below) | **failed** at the certificate (defect 2), 647 s, `ok=77 changed=45` |
| 2 | same, after the fix | `ok=151 changed=43 failed=0`, **992 s** |
| 3 | same again | **`changed=0`**: idempotent |
| — | `wg_mgmt` on `vm-ctl` (defect 3), then the PC's WireGuard app gets the peer by hand | tunnel up, 38–43 ms |
| 4 | plain run over wg-mgmt as `ops` (stage B) | `changed=9`, all expected: SSH closed publicly, root login off, rollback timer armed and cancelled |

First-run flags: `-e ansible_host=<public> -e ansible_user=root -e ssh_permit_root_login=prohibit-password
-e firewall_ssh_public=true` (written at the top of `host_vars/s3-nl.yml`).

**Result:** x-ui, AdGuard (owns port 53), nginx with a Let's Encrypt certificate for the new domain,
wg-mgmt, node exporter, zram; 0 failed units; 423 / 967 MB used. Public: 80, 443, 1111 only. From
Server 1 in Moscow: **1111 20/20, 443 20/20**, 22 closed. Server 1 and Server 2 unchanged except their
wg-mgmt peer lists (applied separately, see below).

## Defects found and fixed

1. **systemd-resolved holds port 53 → AdGuard cannot start.** Debian 13 cloud images (and Ubuntu)
   run resolved's stub listener on 127.0.0.53:53; AdGuard binds 0.0.0.0:53. Server 2 had the stub
   switched off **by hand** in `resolved.conf`, which the code never knew; the lab image has no stub.
   Fix (role `adguard`): where no file says `DNSStubListener=no`, a drop-in does, resolv.conf points
   at resolved's upstream list, resolved restarts before AdGuard starts. Server 2: no change.
2. **The certificate hook stops nginx before nginx exists.** acme.sh ran with
   `--pre-hook "systemctl stop nginx"`; on a new server `certs` runs before `decoy_site` installs
   nginx, the hook fails and acme.sh gives up. The lab uses self-signed certificates and never ran
   acme.sh. Fix (role `certs`): the hooks act only where an nginx unit exists. acme.sh saves them for
   every renewal, and where nginx exists a failed restart still fails loudly.
3. **The control node is a tunnel peer too.** The WSL distro (`vm-ctl`, 10.99.0.1) has its own
   wg-mgmt interface; without S3 as a peer, Ansible over the tunnel got "Required key not available".
   Fix: part of the run order (`-l vm-ctl --tags wg_mgmt` as root; Ansible is the user's pipx install,
   so as root: `/home/<user>/.local/bin/ansible-playbook` with `ANSIBLE_COLLECTIONS_PATH` set).
4. **`-e ansible_host=…` applies to every host in the run, not just the target.** `vm-staging`'s
   endpoint is built from its own `ansible_host`, so the first runs most likely wrote the new
   server's own address as that peer's endpoint; run 4 (no override) wrote it right. Harmless here
   (the peer is a LAN VM), but a trap: prefer a temporary `ansible_host` in the inventory over `-e`.

5. **The firewall's dead-man switch was not disarmed** after stage B. It did what it is for (unlock
   rather than lock out) and Server 3 was open for about 2 h: panel and AdGuard behind
   their logins, AdGuard answering only allowed clients. Found by the state check
   (`docs/status/2026-12-04-state-and-drift.md`); rules re-applied and disarmed. Fix: step 9 below.

6. **Restarts lost by the failed first run.** Run 1 stopped partway, after some configs were written
   but before their handlers ran (`force_handlers` does not help when the run aborts); later runs saw
   the files unchanged and never restarted. Two services kept their package defaults for hours:
   node exporter (no unit filter → ~70 false ServiceDown alerts once scraped, which also made the
   first deploy's health check fail) and journald (no size limits). Both restarted 2026-12-04 17:16
   MSK; ssh and nginx had been reloaded. Fix: after a failed first run, restart the role services
   once (or compare each service's start time with its config's mtime, as done here).

## Run order for the next new exit (from this drill)

1. TCP test from the entry server to the new address (is it filtered from Russia already?).
2. Vault: `vault_<host>_public_ip`, `vault_<host>_domain`, the host's key in
   `vault_wg_mgmt_private_keys` (generated without showing it). Domain's A record → the new address.
3. `hosts.yml` (groups `vps`, `xray_exit` **not first**, `wg_mgmt` via `vps`), `host_vars/<host>.yml`.
4. `--check` on the existing servers: only their wg-mgmt peer lists may change.
5. First run as root over the public address (flags above); then the same again: `changed=0`.
6. Peers: `vm-ctl` (`--tags wg_mgmt`), the PC's WireGuard app by hand, the existing servers
   (`--tags wg_mgmt`, manual).
7. Host key for the tunnel address: add it only if it is the same key as the public address's; then copy that
   verified line to every SSH client: Windows, the WSL control node and the CI runner (`homelab-ci`,
   which reaches exits through the entry's plays). Missed for the CI runner here: `plan` failed once.
8. Plain run over the tunnel (stage B); public SSH closed.
9. **Disarm the firewall's dead-man switch** over the tunnel within 20 min of every run that changed
   the firewall: `ssh <host> sudo homelab-fw-disarm`. Missed in this drill: the switch removed
   Server 3's firewall at 13:50 MSK and it stayed open until 15:52 (defect 5).
10. Ports from outside and from the entry server.

**About 45 minutes of work** once the server exists (16.5 min for the full first run, 11.5 min for the
idempotency run, 4.5 min for stage B), plus fixing the defects above the first time.

## Not done here

- **Server 1's relay to Server 3:** done the same day (14:35 MSK, lab first): balancer with the
  direct fallback through zapret and long-lived relay connections.
- **Database restore** (users, traffic history): not part of this drill.
- **Monitoring:** Server 2's Prometheus scrapes Server 3's node exporter since 16:00 MSK; Server 3
  runs the watcher. CI's plan and deploy still name their hosts explicitly (`s2-lt s1-msk`) and skip
  Server 3.
