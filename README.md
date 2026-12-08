# multihopvpn

**A two-hop VPN, run as code: small VPS instances, Ansible, CI with approvals, and a lab
that rebuilds the service from zero.**

Built and run by one person. The VPN was already in use before this repo, and some users
have been paying for access for about a year. Changes go through pull requests, with
runbooks for operating the service and test logs showing what worked.

[![license: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![lint](https://github.com/kuceravyjura/multihopvpn/actions/workflows/lint.yml/badge.svg)](https://github.com/kuceravyjura/multihopvpn/actions/workflows/lint.yml)
[![deploy](https://github.com/kuceravyjura/multihopvpn/actions/workflows/deploy.yml/badge.svg)](https://github.com/kuceravyjura/multihopvpn/actions/workflows/deploy.yml)
![Ansible](https://img.shields.io/badge/Ansible-ee0000?logo=ansible&logoColor=white)
![Debian 13](https://img.shields.io/badge/Debian-13-a81d33?logo=debian&logoColor=white)
![Xray / 3x-ui](https://img.shields.io/badge/Xray-3x--ui-2b6cb0)

Users press "on" in their VPN app and connect to one address. The **entry server** decides
what takes the relay to the **exit server**. Everything else goes out directly. AdGuard
Home filters DNS, and the Telegram bot gives users their profiles and QR codes.

The same Ansible code builds a fresh pair of servers. Use it to run your own setup or
rebuild the lab and test changes before they reach production.

[Set it up yourself](#set-it-up-yourself) · [Production and lab evidence](#production-and-lab-evidence)

## Contents

- [Highlights](#highlights)
- [Engineering practices](#engineering-practices)
- [How traffic flows](#how-traffic-flows)
- [How changes ship](#how-changes-ship)
- [Recovery and monitoring](#recovery-and-monitoring)
- [Production and lab evidence](#production-and-lab-evidence)
- [Set it up yourself](#set-it-up-yourself)
- [Documentation](#documentation)
- [Repository layout](#repository-layout)
- [Tech stack](#tech-stack)
- [Working on this repository's own servers](#working-on-this-repositorys-own-servers)

## Highlights

- **Split routing that keeps up by itself.** A hand-made list plus a public block list for the
  entry's country (Russia's by default), refreshed nightly, decide what takes the relay
  ([ADR 0008](docs/adr/0008-relay-by-block-list.md)).
- **The relay uses the exit's own website.** VLESS + REALITY uses that site as its TLS target
  ([ADR 0006](docs/adr/0006-reality-camouflage.md)).
- **Panels from code.** Inbounds, routing, relay and WARP are generated from Ansible; keys are made
  on the server and kept; 3x-ui upgrades go through the lab first ([ADR 0011](docs/adr/0011-panels-from-code.md)).
- **Pull request → plan → approval → deploy.** A self-hosted runner shows what would change on
  the production hosts. Approved deploys run health checks between hosts
  ([ADR 0012](docs/adr/0012-ci-runner.md)).
- **Rebuild from zero.** The lab build starts with two empty VMs and finishes with a real
  client passing traffic through both hops ([runbook 15](docs/runbooks/15-build-from-code.md)).
- **Certificates from code.** Let's Encrypt issues certificates for a domain or an IP address.
  Service restarts after renewal are scheduled for overnight hours
  ([runbook 17](docs/runbooks/17-certificates.md)).
- **New users from Telegram.** The bot gives users WireGuard configs and QR codes, direct VLESS
  profiles, and a subscription QR on the production entry
  ([onboarding runbook](docs/runbooks/13-users-from-telegram.md)).
- **Can users actually open the site?** Probes check from the entry, through the same route
  users take, and from the exit. An alert fires if the exit can reach a site and users can't
  ([ADR 0007](docs/adr/0007-reachability-checker.md)).

## Engineering practices

| Practice | How it is done here |
|---|---|
| Linux administration and hardening | an [audit](docs/inventory/README.md) of two hand-built servers before any code touched them; key-only SSH, `ops` with sudo, unattended upgrades ([test log](docs/tests/2026-11-22-first-ansible-runs.md)) |
| Network security | default-deny nftables with a dead-man switch ([ADR 0002](docs/adr/0002-firewall-own-nftables-table.md), [runbook 02](docs/runbooks/02-firewall-change.md)); admin access only over a WireGuard management network ([ADR 0001](docs/adr/0001-management-overlay.md)) |
| Infrastructure as code | Ansible roles tested with repeat lab runs and linted in CI ([roles](ansible/roles/README.md)) |
| CI/CD | plan on pull request, deploy after approval with health checks, secrets kept off public logs ([ADR 0012](docs/adr/0012-ci-runner.md), [runbook 16](docs/runbooks/16-ci-runner.md)) |
| Monitoring and alerting | Prometheus, Alertmanager, blackbox probes in both directions, a watcher for the watcher ([ADR 0005](docs/adr/0005-monitoring-placement.md), [runbook 07](docs/runbooks/07-monitoring.md)) |
| Backup and disaster recovery | nightly backups, encrypted off-site kit, a monthly restore drill ([runbook 08](docs/runbooks/08-recovery-kit.md), [runbook 09](docs/runbooks/09-recover-from-zero.md)) |
| Incident response | Incident timelines, recovery checks, and follow-up actions ([postmortems](docs/postmortems/)) |
| DNS and TLS | AdGuard Home over DoH/DoT/DoQ, Let's Encrypt for domains and IP addresses, renewals without daytime restarts ([runbook 17](docs/runbooks/17-certificates.md)) |
| Planning and documentation | [Architecture decisions](docs/adr/README.md), [runbooks](docs/README.md), and a [roadmap](docs/roadmap.md) |

## How traffic flows

<p align="center"><img src="docs/img/routing.svg" alt="Users connect to the entry server in their own country. Domestic traffic leaves directly; services blocked there go over a relay to the exit server abroad. DNS goes through the relay to AdGuard Home on the exit server, with a 1.1.1.1 fallback if the exit server is down." width="100%"></p>

Production runs on three small VPS instances. The active path uses the entry and its current
exit. The previous exit still serves its own users. The [Remnawave lab](docs/adr/0014-fleet.md)
is used for multi-entry testing.

- **One address for users.** The entry server decides per connection: blocked services over the
  relay to the global internet, everything else directly to the domestic internet. It is an
  allow-list: nothing crosses the border unless listed, the opposite of the usual "everything
  abroad except domestic sites", so far less traffic takes the relay.
- **A fixed front door.** I wanted to be able to replace the exit without asking everyone to
  set up their devices again. When the previous exit stopped accepting connections, the entry
  switched to a new relay and users kept their existing profiles
  ([postmortem](docs/postmortems/2026-12-04-relay-exit-unreachable.md)).
- **DNS** from users is caught on port 53 and sent through the relay to AdGuard Home
  (DNS-over-HTTPS), which blocks ads and trackers and asks Quad9 / Control D over encrypted DNS
  ([ADR 0004](docs/adr/0004-per-user-dns-identity.md)).
- **Reliability over cleverness.** If the exit server is down, the entry answers DNS from 1.1.1.1
  after 1.5 s and domestic traffic keeps working; users never change anything
  ([runbook 05](docs/runbooks/05-moscow-dns-via-adguard.md)).

## How changes ship

```mermaid
flowchart LR
    PR["Pull request"] --> LINT["lint<br/>(GitHub runners)"]
    PR --> PLAN["Ansible plan<br/>(self-hosted runner)"]
    PLAN --> MERGE["merge to main"]
    MERGE --> OK{"owner<br/>approves"}
    OK --> H1["Health check"] --> S3["Active exit"] --> H2["Health check"]
    H2 --> S2["Previous exit"] --> H3["Health check"] --> S1["Entry"] --> H4["Health check"]
    LAB["lab-build (manual):<br/>empty VMs → working chain<br/>→ second run → real client"] -.-> PR
```

- **Lint** runs on every push. **Plan** runs `ansible-playbook --check` against the production hosts from a
  self-hosted runner in its own WSL distro, which is off unless switched on ([runbook 16](docs/runbooks/16-ci-runner.md)).
- **Deploy** waits for approval, updates the exits first, and stops at the first failed health
  check. Apply firewall, SSH, and management tunnel changes from an open admin session so
  access can be checked before closing it.
- GitHub shows task names and counts. Full Ansible logs stay on the runner.

## Recovery and monitoring

- **Recover.** Nightly database and configuration backups go into an encrypted off-host
  recovery kit. The runbook covers rebuilding from that kit and checking the result with a
  real client
  ([runbook 08](docs/runbooks/08-recovery-kit.md), [runbook 09](docs/runbooks/09-recover-from-zero.md)).
- **Observe.** Prometheus checks the production hosts, and Alertmanager sends Telegram alerts
  for things like stale backups, expiring certificates, and failed probes. A separate watcher
  uses ntfy if monitoring itself goes down. Grafana shows the history
  ([ADR 0005](docs/adr/0005-monitoring-placement.md), [runbook 07](docs/runbooks/07-monitoring.md)).

## Production and lab evidence

| Check | Result |
|---|---|
| Production exit replacement | Provisioned a new exit from a clean cloud image and restored the relay behind the existing entry. [Postmortem](docs/postmortems/2026-12-04-relay-exit-unreachable.md) |
| Production subscriptions | The Telegram bot issued a QR that refreshed in Happ over VLESS. The subscription was unreachable outside the tunnel, and existing WireGuard access still worked. [Pilot](docs/adr/0015-subscriptions.md#verification) |
| Staging rebuild | Provisioned two Debian VMs in 9 min 26 s. Real WireGuard and VLESS requests passed, the exit recorded relay traffic, and AdGuard answered over DoH. [Test log](docs/tests/2026-12-08-portfolio-rebuild.md) |
| Off-host recovery | Restored the panel database and DNS configuration to clean staging in about 15 minutes and connected a VLESS client using the restored state. [Restore drill](docs/tests/2026-11-22-first-ansible-runs.md#phase-7-first-monthly-restore-drill-runbook-09) |

## Set it up yourself

Two fresh VPS and one command ([ADR 0013](docs/adr/0013-one-command-setup.md),
[plan](docs/archive/plans/one-command-setup.md)).

**You need:**
- **Two servers** running Debian 13 that let root in with your SSH key, as most providers set
  them up. The entry server, where users connect, needs 512 MB and sits in the users' country.
  The exit server, where blocked traffic leaves, needs 1 GB and sits abroad.
- **One machine to run it from:** Linux or WSL, with `ansible-core` (`pip install ansible-core`)
  and `ssh`.
- **A domain (optional).** Point `entry.<domain>` and `exit.<domain>` at the two servers first.
  Without one, certificates are issued for the addresses. Everything still works, except Android's
  system "Private DNS", which needs a name.

**Run:**
```bash
scripts/new-homelab.sh mysetup --entry <entry address> --exit <exit address> [--domain <domain>]
```

**What it does:**
1. Asks you to confirm the servers' host keys.
2. Writes `ansible/inventories/mysetup/` and an encrypted vault (password in
   `~/.ansible/mysetup-vault-pass`; back it up).
3. Builds both servers: first as root, then as `ops`, which closes root's login.

**What you get at the end:**
- the panel and AdGuard logins, and how to reach them (an SSH tunnel: management ports never face
  the internet);
- the first user's VLESS link and WireGuard config with QR codes, in `backups/mysetup/`.

Running it again is safe: it keeps what it made and continues the build. Later changes go through
the same playbook: `ansible-playbook -i inventories/mysetup/hosts.yml --vault-password-file ... site.yml`.

**Off by default, switched on in the inventory when wanted:**
- the Telegram bot (users, `/check`) and alerts;
- the monitoring stack on the exit;
- the reachability checks;
- the management tunnel.

[`vault.example.yml`](ansible/vault.example.yml) lists the secrets each one needs.

### Another country

The defaults are set for Russia. For another country, change these in your inventory
(`inventories/<name>/group_vars/xray_entry.yml`) before the first build:

| What | Setting | Default |
|---|---|---|
| The country's block list (what takes the relay) | `geodata_url` (a `geosite.dat` with a `.sha256sum` next to it) and `xui_relay_blocklist` (its category) | Russia's list from runetfreedom |
| The entry's camouflage: a popular site in that country ([ADR 0006](docs/adr/0006-reality-camouflage.md)) | `xui_entry_inbounds` (`target`, `names`) | `ya.ru` |
| Sites the reachability checks watch | `reach_sites` | popular sites blocked in Russia, plus `ya.ru` as a control |
| Your own additions to the relay | `xui_relay_domains` | none |

## Documentation

| | |
|---|---|
| **Architecture decisions** ([`docs/adr/`](docs/adr/)) | [0001](docs/adr/0001-management-overlay.md) management WireGuard network · [0002](docs/adr/0002-firewall-own-nftables-table.md) firewall in its own nftables table · [0003](docs/adr/0003-panel-state-and-admin-access.md) panel state and admin access · [0004](docs/adr/0004-per-user-dns-identity.md) per-user DNS identity · [0005](docs/adr/0005-monitoring-placement.md) monitoring placement · [0006](docs/adr/0006-reality-camouflage.md) Reality camouflage · [0007](docs/adr/0007-reachability-checker.md) reachability checker · [0008](docs/adr/0008-relay-by-block-list.md) relay by block list · [0009](docs/adr/0009-traffic-stats.md) traffic per user · [0010](docs/adr/0010-users-from-telegram.md) users from Telegram · [0011](docs/adr/0011-panels-from-code.md) panels from code · [0012](docs/adr/0012-ci-runner.md) CI runner · [0013](docs/adr/0013-one-command-setup.md) one-command setup · [0014](docs/adr/0014-fleet.md) a fleet, failover-tested in the lab |
| **Runbooks** ([`docs/runbooks/`](docs/runbooks/)) | from the [first Ansible run](docs/runbooks/01-first-ansible-run.md) and [firewall changes](docs/runbooks/02-firewall-change.md) to [recovering from zero](docs/runbooks/09-recover-from-zero.md), [building from code](docs/runbooks/15-build-from-code.md), [the CI runner](docs/runbooks/16-ci-runner.md) and [certificates](docs/runbooks/17-certificates.md) |
| **Postmortems** ([`docs/postmortems/`](docs/postmortems/)) | [panel node-sync storm](docs/postmortems/2026-11-22-panel-node-sync-storm.md) · [TLS certificates expiring "sometimes"](docs/postmortems/2026-11-22-tls-certificates.md) · [AdGuard as an open resolver](docs/postmortems/adguard-open-resolver.md) |
| **Plans, research, archive** | [roadmap](docs/roadmap.md) · research: [CI runner options](docs/research/ci-runner-options.md) · [mobile whitelist blocks](docs/research/whitelist-bypass-options.md) (not built) · finished plans: [CI deploys](docs/archive/plans/ci-deploys.md) · [one-command setup](docs/archive/plans/one-command-setup.md) · map of all docs: [docs/README.md](docs/README.md) |

## Repository layout

| Path | Contents |
|---|---|
| `ansible/site.yml` | Main playbook for the service hosts and the home control node |
| `ansible/fleet.yml` | The fleet lab: a Remnawave panel with entry and exit nodes, managed over its own WireGuard network with SSH certificates; `scripts/fleet-build.sh` builds it from zero and tests failover ([ADR 0014](docs/adr/0014-fleet.md), [runbook 18](docs/runbooks/18-fleet-lab.md)) |
| `ansible/setup.yml` | The generator: a new setup's inventory and vault from two addresses |
| `ansible/group_vars/all/` | The shared design: the chain, the management tunnel, certificate paths |
| `ansible/inventories/<name>/` | One setup each: hosts, settings, encrypted vault (this repository's: `home`) |
| `ansible/roles/` | **Base:** `common`, `hardening`, `wg_mgmt`, `firewall` · **VPN:** `xui`, `xui_config`, `certs`, `geodata`, `adguard`, `dns_identity`, `decoy_site` · **Backups:** `backup`, `recovery_kit` · **Monitoring:** `node_exporter`, `blackbox_exporter`, `monitoring`, `watcher`, `grafana`, `reach`, `reach_bot`, `xui_exporter` · **CI:** `gha_runner` ([details](ansible/roles/README.md)) |
| `scripts/` | `new-homelab.sh` (one-command setup), CI on/off (`Start-Ci.ps1`, `Stop-Ci.ps1`), CI helpers, backup pull, lab client test |
| `homelab-vms/` | Hyper-V lab VMs |
| `docs/` | ADRs, runbooks, postmortems, plans, test logs |
| `.github/workflows/` | `lint`, `plan` (pull requests), `deploy` (after approval), `lab-build` (manual) |

## Tech stack

| Area | Tools |
|---|---|
| VPN | Xray via 3x-ui (VLESS + Reality, XHTTP, WireGuard inbounds), Cloudflare WARP |
| DNS | AdGuard Home (DNS-over-HTTPS / TLS / QUIC), nginx |
| Configuration | Ansible, Ansible Vault, nftables, systemd |
| Certificates | acme.sh, Let's Encrypt (domain and IP-address certificates) |
| CI/CD | GitHub Actions, a self-hosted runner in WSL |
| Lab | Hyper-V, Debian 13 VMs with clean checkpoints |
| Monitoring | Prometheus, Alertmanager, blackbox and node exporters, Grafana, Telegram, ntfy |
| Backups | restic, rclone, Google Drive |

## Working on this repository's own servers

1. **Back up first** ([runbook 00](docs/runbooks/00-inventory-and-backup.md)) and set up Ansible in
   WSL ([runbook 01](docs/runbooks/01-first-ansible-run.md)).
2. **Change in a branch, open a pull request.** The plan job shows what would change on each
   server; anything that touches a server is explained before it is approved.
3. **Lab first** for anything that builds or upgrades: fresh lab VMs (one command, about a minute) and `lab-build`
   ([runbook 15](docs/runbooks/15-build-from-code.md)).
4. **Merge and approve the deploy.** It checks health before the rollout and after each host.

**Safety rules**
1. Firewall, SSH and tunnel changes go from the PC, never CI, with a second session open and the
   provider's web console checked ([runbook 02](docs/runbooks/02-firewall-change.md)).
2. Commit before applying, so there is always a known-good version.
3. Secrets live only in the encrypted vault. No real IPs, UUIDs, keys, domains or client names
   anywhere else in the repository.

## License

[MIT](LICENSE).
