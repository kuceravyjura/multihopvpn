# VPN Homelab

I built and operate a small VPN service on Debian VPS instances. I use Ansible to configure the
hosts and GitHub Actions to preview and deploy changes. A Hyper-V lab lets me test rebuilds and
configuration changes before applying them to production.

## Architecture

```mermaid
flowchart LR
    Client["WireGuard or VLESS client"] --> Entry["Entry server"]
    Entry -->|Direct traffic| Internet["Internet"]
    Entry -->|Selected traffic| Exit["Relay exit"]
    Exit --> Internet
    Exit --> DNS["AdGuard Home"]
```

Client profiles point at the entry. Xray routes selected traffic through the exit and sends
other traffic directly. This lets me replace an exit while keeping the entry profiles on
users' devices. Production currently has one entry for the served region. The Remnawave
multi-entry setup is a separate [lab deployment](docs/adr/0014-fleet.md).

The [Telegram bot](docs/runbooks/13-users-from-telegram.md) provisions WireGuard and direct
VLESS profiles. On the production entry it also issues a subscription QR. The client imports
a direct profile first and uses that connection to refresh the subscription.
[Subscription design and pilot results](docs/adr/0015-subscriptions.md).

## What I operate

| Area | Implementation |
|---|---|
| Provisioning | Ansible roles for Debian, nftables, WireGuard management access, 3x-ui, AdGuard Home, certificates, monitoring, and backups. [Roles](ansible/roles/README.md) |
| CI and deployments | Lint and secret scanning on GitHub-hosted runners. A self-hosted runner previews changes with Ansible check mode. Production deploys require approval and stop if a host health check fails. [CI runbook](docs/runbooks/16-ci-runner.md) |
| Monitoring | Prometheus, Alertmanager, blackbox probes, and Grafana. Probes check connectivity and the certificate a service actually serves. [Monitoring runbook](docs/runbooks/07-monitoring.md) |
| Recovery | Nightly state backups and an encrypted off-host recovery kit. The lab can rebuild infrastructure from code or restore saved service state. [Recovery runbook](docs/runbooks/09-recover-from-zero.md) |

## Evidence

| What I tested | Result |
|---|---|
| Fresh staging rebuild | Provisioned two Debian VMs from code in 9 min 26 s. Real WireGuard and VLESS clients passed, the exit recorded relayed traffic, and AdGuard answered over DoH. [Test log](docs/tests/2026-12-08-portfolio-rebuild.md) |
| Production exit replacement | Built a replacement exit from a clean cloud image and switched the relay behind the existing entry. The repeat provisioning run reported zero changes. [Postmortem](docs/postmortems/2026-12-04-relay-exit-unreachable.md) |
| Off-host state recovery | Restored the panel database and DNS configuration to clean staging in about 15 minutes. A VLESS client built from the restored state completed real requests. [Restore drill](docs/tests/2026-11-22-first-ansible-runs.md#phase-7-first-monthly-restore-drill-runbook-09) |
| Production subscription rollout | The Telegram bot delivered a QR that refreshed in Happ on Android. Existing WireGuard still worked, and the subscription was unreachable outside the tunnel. [Pilot results](docs/adr/0015-subscriptions.md#verification) |
| Panel incident recovery | Bidirectional panel sync corrupted inbound state. The restore and follow-up checks established why panel state must be compared with live Xray before a restart. [Postmortem](docs/postmortems/2026-11-22-panel-node-sync-storm.md) |

## Reproduce the setup

The [from-zero build runbook](docs/runbooks/15-build-from-code.md) describes how to provision the
Hyper-V lab and test it with real clients. The [setup generator](docs/adr/0013-one-command-setup.md)
creates a separate Ansible inventory and vault for a new pair of hosts.

- [Ansible playbook](ansible/site.yml)
- [Architecture decisions](docs/adr/README.md)
- [Operations and recovery runbooks](docs/README.md)
- [Postmortems](docs/postmortems/)
- [Roadmap](docs/roadmap.md)

Licensed under [MIT](LICENSE).
