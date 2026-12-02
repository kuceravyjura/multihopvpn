# Runbook 18: the fleet lab (Remnawave, ADR 0014)

**Result:** four empty Debian 13 VMs become a Remnawave fleet in one run: a panel, an entry node
and two exit nodes, the entry relaying to the exits through a balancer, and a test user whose
subscription carries a real client through both hops. Lab only; production stays on 3x-ui
(runbook 15).

| VM | Group | Size | Address | Runs |
|---|---|---|---|---|
| `fleet-panel` | `fleet_panel` | 2 vCPU, 2 GB | 192.168.0.80 | Remnawave panel (backend, PostgreSQL, Valkey) |
| `fleet-entry1` | `fleet_entry` | 1 vCPU, 1 GB | 192.168.0.81 | node: users connect here (Reality, 443) |
| `fleet-exit1`, `fleet-exit2` | `fleet_exit` | 1 vCPU, 1 GB each | .82, .83 | node: the relay's other end (8443) |

(`homelab-vms/fleet-lab.psd1`, inventory group `fleet` in `inventories/home`.) About 5 GB of the
PC's memory while running.

## 1. Build

```powershell
.\homelab-vms\New-LabFleet.ps1 -Fleet .\homelab-vms\fleet-lab.psd1 -Recreate     # ~2.5 min
```
```bash
for ip in 80 81 82 83; do ssh-keygen -R 192.168.0.$ip; done
cd ansible
ansible-playbook fleet.yml -e ansible_user=root -e ssh_permit_root_login=prohibit-password   # ~20 min
ansible-playbook fleet.yml                    # as ops: only SSH hardening changes
ansible-playbook fleet.yml --check            # 0 changes
cd .. && scripts/fleet-client-test.sh         # "fleet client test: PASSED"
```

What the run does:
- **Every host:** `common`, `hardening`, `firewall`, `docker_host` (Docker from Debian's packages).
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
    - one node per host, one subscription host per entry.
  - Reality keys come from the panel's own x25519 tool, once, and are kept in
    `remnawave-fleet.json`. Anything the inventory does not name (other users, nodes, hosts) is
    left alone.
- **Nodes** (`remnawave_node`): the agent with the panel's key, kept across runs
  (`remnawave_node_rekey: true` takes a fresh one).

## 2. Firewall

| Port | Open to |
|---|---|
| 443 on entries | everyone (users) |
| 8443 on exits | the entries only |
| 2222 (node agent) | the panel only: the agent listens on every address and has no bind setting |
| panel API 3000, metrics 3001 | nobody: 127.0.0.1 on the panel |

The panel and the exits publish nothing to everyone, so they set `firewall_no_public_ports: true`
(the firewall role otherwise stops on empty port lists).

## 3. Use the dashboard

Over an SSH tunnel (it listens on the panel's 127.0.0.1):
```bash
ssh -L 3000:127.0.0.1:3000 ops@192.168.0.80
sudo cat /root/.homelab/remnawave-admin.json     # on the panel: the login
```
Then `http://localhost:3000` in a browser. The backend expects a reverse proxy; behind none, the
browser needs the headers `X-Forwarded-Proto: https` and `X-Forwarded-For` (not yet set up: an
nginx front with a certificate is the next step for a public subscription page).

## 4. Clean up

```powershell
.\homelab-vms\New-LabFleet.ps1 -Fleet .\homelab-vms\fleet-lab.psd1 -Remove
```

## Builds

- 2026-12-02, from zero: build 20 min 49 s (four VMs, mostly Docker and images on one disk); second
  run only SSH hardening; `--check` 0 changes; client 5/5 through the chain; firewall as above
  (checked from the PC, the panel and the entry).
