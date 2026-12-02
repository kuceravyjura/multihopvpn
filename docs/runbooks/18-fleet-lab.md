# Runbook 18: the fleet lab (Remnawave, ADR 0014)

**Result:** five empty Debian 13 VMs become a Remnawave fleet in one run: a panel, two entry nodes
and two exit nodes, the entry relaying to the exits through a balancer, and a test user whose
subscription carries a real client through both hops. Lab only; production stays on 3x-ui
(runbook 15).

| VM | Group | Size | Address | Runs |
|---|---|---|---|---|
| `fleet-panel` | `fleet_panel` | 2 vCPU, 2 GB | 192.168.0.80 | Remnawave panel (backend, PostgreSQL, Valkey) |
| `fleet-entry1`, `fleet-entry2` | `fleet_entry` | 1 vCPU, 1 GB each | .81, .84 | node: users connect here (Reality, 443) |
| `fleet-exit1`, `fleet-exit2` | `fleet_exit` | 1 vCPU, 1 GB each | .82, .83 | node: the relay's other end (8443) |

(`homelab-vms/fleet-lab.psd1`, inventory group `fleet` in `inventories/home`.) About 6 GB of the
PC's memory while running. Management addresses: the panel 10.98.0.1, entries 10.98.0.1x, exits
10.98.0.2x, the controller (WSL) 10.98.0.2.

**One command for all of it, with failover tests: `scripts/fleet-build.sh` (section 5).**

## 0. Once: keys and the controller

```bash
scripts/fleet-secrets-init.sh     # CA keys and the hub's key -> group_vars/fleet/vault.yml (encrypted)
scripts/fleet-controller.sh       # sudo: this WSL joins wg-fleet, trusts the host CA
```
Both refuse or skip what already exists. The CA keys are as sensitive as root on every fleet host:
vault only. Losing them means rebuilding the fleet (every host trusts only them).

## 1. Build

```powershell
.\homelab-vms\New-LabFleet.ps1 -Fleet .\homelab-vms\fleet-lab.psd1 -Recreate     # ~2.5 min
```
```bash
scripts/fleet-ssh-cert.sh                          # an 8-hour certificate for ops
cd ansible
ansible-playbook fleet.yml -e fleet_bootstrap=true # ~20 min: as root over the LAN
ansible-playbook fleet.yml                         # as ops over wg-fleet: closes SSH on the LAN
ansible-playbook fleet.yml --check                 # 0 changes
cd .. && scripts/fleet-client-test.sh              # "fleet client test: PASSED"
```
No `ssh-keygen -R` after a rebuild: the bootstrap trusts a new host's key once, in a throwaway
file (`~/.ssh/known_hosts.fleet-bootstrap`); after that the host shows a certificate from the
host CA, which `known_hosts` trusts for all of `10.98.0.*`.

What the run does:
- **Every host:** `common`, `fleet_tunnel`, `hardening`, `ssh_ca`, `firewall`, `docker_host`.
  - `fleet_tunnel`: `wg-fleet`. The panel is the hub (its key from the vault, so the controller's
    side never changes); a node makes its own key, which never leaves it, and dials the panel.
    The hub's peer list is built from every host in the run, so `fleet.yml` refuses `-l`.
  - `ssh_ca`: trusts the user CA; a host certificate (names: host name, tunnel and LAN address),
    signed on the controller with the vault's host CA, re-signed only when something differs or
    30 days before expiry. After the bootstrap: `AuthorizedKeysFile none`.
- **Panel** (`remnawave_panel`):
  - pinned images; secrets generated on the host (`/root/.homelab/remnawave-secrets.json`);
  - the first admin (`remnawave-admin.json`), then an API token for automation
    (`remnawave-api-token`). The admin's login token is accepted only with the dashboard's
    `X-Remnawave-Client-Type: browser` header; it is used once, for the token;
  - `rw_apply.py` makes the panel match the inventory:
    - profiles `fleet-entry`, `fleet-exit`: whole Xray configs; the entry has a relay outbound per
      exit, an observatory and a `leastPing` balancer;
    - squads `fleet-relay`, `fleet-users`;
    - the relay user, whose fixed UUID is the entries' credential at the exits;
    - the test user `fleet-test`;
    - one node per host (the panel reaches its agent over wg-fleet), one subscription host per
      entry.
  - Reality keys come from the panel's own x25519 tool, once, and are kept in
    `remnawave-fleet.json`. Anything the inventory does not name (other users, nodes, hosts) is
    left alone.
- **Nodes** (`remnawave_node`): the agent with the panel's key, kept across runs
  (`remnawave_node_rekey: true` takes a fresh one).

## 2. Access and firewall

```bash
ssh ops@10.98.0.1                               # the panel
ssh -J ops@10.98.0.1 ops@10.98.0.11             # a node, through the panel
```
A certificate is needed (`scripts/fleet-ssh-cert.sh`, 8 hours); keys alone are refused.

| Port | Open to |
|---|---|
| 443 on entries | everyone (users) |
| 8443 on exits | the entries only |
| UDP 51820 on the panel | everyone: the wg-fleet hub (WireGuard answers nothing without a key) |
| 22 (SSH), 2222 (node agent) | wg-fleet only |
| panel API 3000, metrics 3001 | nobody: 127.0.0.1 on the panel |

No public SSH, also no fallback on the entries: an open SSH port next to a site on 443 shows a
censor's probe that this is an administered VPS, and a certificate does not protect against an
sshd bug before login. A node whose tunnel is down is replaced, not repaired (ADR 0014).

## 3. Use the dashboard

Over an SSH tunnel (it listens on the panel's 127.0.0.1):
```bash
ssh -L 3000:127.0.0.1:3000 ops@10.98.0.1
sudo cat /root/.homelab/remnawave-admin.json     # on the panel: the login
```
Then `http://localhost:3000` in a browser. The backend expects a reverse proxy; behind none, the
browser needs the headers `X-Forwarded-Proto: https` and `X-Forwarded-For` (not yet set up: an
nginx front with a certificate is the next step for a public subscription page).

## 4. Clean up

```powershell
.\homelab-vms\New-LabFleet.ps1 -Fleet .\homelab-vms\fleet-lab.psd1 -Remove
```

## 5. The whole proof: fleet-build

```bash
scripts/fleet-build.sh            # ~45 min; --keep leaves the VMs running
```
From the owner's WSL (it drives Hyper-V through `powershell.exe`). Stops at the first failed step
and prints a summary; full logs in `~/fleet-logs/build-<time>/`.

1. VMs from zero; a fresh 8-hour certificate if the current one has less than 2 hours left.
2. Ansible: bootstrap, the run that closes LAN SSH, then a run that must change nothing.
3. Port scan from the LAN: only 443 on the entries.
4. A client through every entry, from the subscription only.
5. **Exit failure:** `fleet-exit1` powered off; after 30 s every entry still gets through.
6. **Entry blocked:** `fleet-entry2` destroyed and rebuilt at a new address (.85). Only that host
   is bootstrapped (`fleet_bootstrap: true` as a host var from an extra inventory file; the rest
   run over the tunnel). The subscription then names .85, not .84, and a client gets through.
7. All VMs removed.

Replacing a real blocked entry is the same as step 6: new server, its new address in the
inventory, `fleet_bootstrap: true` on that host for one run, then a normal run. Users refresh
their subscription; nothing else changes for them.

## Builds

- 2026-12-02, from zero: build 20 min 49 s (four VMs, mostly Docker and images on one disk); second
  run only SSH hardening; `--check` 0 changes; client 5/5 through the chain; firewall as above
  (checked from the PC, the panel and the entry).
- 2026-12-02, step 4 (wg-fleet, SSH certificates), from zero: bootstrap 20 min 47 s; second run
  over the tunnel and `--check` 0 changes; client 5/5; from the LAN only 443 on the entry answers;
  a key without a certificate, and root, are refused.
- 2026-12-02, step 5, `scripts/fleet-build.sh` (panel, 2 entries, 2 exits): **PASSED in 41 min
  36 s**. VMs 3 min, bootstrap 24 min 42 s, run over the tunnel 1 min 15 s, then 0 changes; LAN
  scan 443 on the entries only; clients 5/5 through each entry; one exit off: 5/5 through both
  entries; entry rebuilt at a new address in 8 min 10 s, the subscription names the new address
  and a client gets through 5/5.
