# Roadmap 1 (2026-11-21 – 2026-12-02): finished

> Archived 2026-12-03: phases 0–8 and features A–F done, H's lab done. What was left moved to
> the current [roadmap](../roadmap.md).

**Goal:** turn two small VPS servers and a home PC into infrastructure that is managed as code,
monitored, backed up and documented, without the VPN's users ever having to change anything on
their devices.

Started 2026-11-21 from an inventory of two hand-built servers. Status on 2026-12-01: phases 0–8
and roadmap items A–F done; G (extras) not started.

## Phases

| # | Phase | Outcome | Details |
|---|---|---|---|
| 0 | Inventory and safety net | Backups of both servers, inventory pages, read-only health-check script | [inventory](../inventory/README.md), runbook 00 |
| 1 | Quick security fixes | Public Portainer and admin UIs removed or closed; SSH password login found on and closed; stuck security updates repaired; disks 86 % → 59 % and 72 % → 41 %; expired DNS certificate fixed | [TLS postmortem](../postmortems/2026-11-22-tls-certificates.md) |
| 2 | Home lab and management network | Ansible in WSL, a staging VM on Hyper-V, encrypted vault; a WireGuard management network reaches both servers | ADR 0001, runbook 03 |
| 3 | Everything in Ansible | Default-deny firewall with a dead-man switch, hardened SSH, root login off; a fresh VM becomes a copy of Server 2 in one run (4.5 min) | ADR 0002, 0003, [test log](../tests/2026-11-22-first-ansible-runs.md) |
| 4 | Filtered DNS for entry users | All entry users' DNS goes through the relay to AdGuard, with a 1.5 s fallback | runbook 05 |
| 5 | Retire wg-easy | Users moved to 3x-ui with the same keys and port, devices untouched; Docker removed | runbook 06 |
| 6 | Monitoring and alerts | Prometheus and Alertmanager, probes in both directions, Telegram alerts in ~1.5 min, a dead man's switch for the monitoring itself, Grafana | ADR 0005, runbook 07 |
| 7 | Backups and disaster recovery | Nightly backups; an encrypted recovery kit on Google Drive; a drill rebuilt Server 2 from the kit alone in ~15 min | runbooks 04, 08, 09 |
| 8 | CI/CD | Pull request → plan on both servers → approval → deploy with health checks; public logs carry no server output | ADR 0012, runbook 16 |

## Features beyond the plan

| | Feature | Status |
|---|---|---|
| A | Relay camouflage: the relay borrows the exit's own site; every camouflage target is probed | done (ADR 0006) |
| B | Reachability checker and Telegram `/check` | done (ADR 0007); led to relaying Russia's whole block list (ADR 0008) |
| C | Traffic per user | done (ADR 0009) |
| D | Users from Telegram: new user, device, config and QR code, applied live | done (ADR 0010) |
| E | Build from zero: panels from code, then one-command setup for a new owner | done (ADR 0011, 0013) |
| F | CI deploys and a from-zero lab build in CI | done (ADR 0012) |
| G | Extras: a page for users' own traffic, central logs (Loki), single sign-on, VMs from Packer or Terraform | not started |
| H | A fleet: N entries and M exits on Remnawave, failover tested in the lab | lab done 2026-12-02 (`scripts/fleet-build.sh` passes); cloud module open ([ADR 0014](../adr/0014-fleet.md)) |

Options written up but not built: [mobile whitelist blocks](../research/whitelist-bypass-options.md).

## Where the plan changed, and why

The first plan was written before the servers were understood. These changes came from what was
measured on the way:

- **Monitoring moved from a home VM to Server 2.** The home PC is off every night, so home-based
  alerting would sleep exactly when nobody watches; Server 1 cannot reach Telegram at all
  ([ADR 0005](../adr/0005-monitoring-placement.md)).
- **SSH stays bound to all addresses** instead of only the management address: the firewall
  already limits it, and binding would remove SSH exactly when the tunnel or firewall fails
  ([ADR 0003](../adr/0003-panel-state-and-admin-access.md)).
- **Per-user DNS names were built, tested and parked:** they would take away the entry's DNS
  fallback, and reliability comes first ([ADR 0004](../adr/0004-per-user-dns-identity.md)).
- **Panels went from "restored from backups" to "built from code"** once 3x-ui's API made it
  possible ([ADR 0011](../adr/0011-panels-from-code.md)).
- **CI: GitHub with a self-hosted runner, not Gitea**, in a WSL distro that uses no memory while
  off. Firewall and SSH changes stay out of CI on purpose: a mistake there locks you out, and
  the dead-man switch needs a person ([ADR 0012](../adr/0012-ci-runner.md)).

## Open

- Clean-ups: old acme.sh entries on both servers, the incident databases (after 2026-12-06).
- Server 2's certificates from certbot to the `certs` role.
- Three stale relay clients on an old camouflage name (on hold).
- Branch protection for `main`.
