# ADR 0014: a fleet: Remnawave with N entries and M exits, created by Terraform, proven in the lab

**Status:** proposed 2026-12-01. Stack chosen by the owner: **Remnawave for the fleet, 3x-ui stays
on the existing pair** (hybrid). Step 1 is a spike that can still overturn it (see "Decision").

## Context

The design today is one entry and one exit (ADR 0013 lists "more than one entry or exit" as out
of scope). That is enough for about 20 people. It stops being enough with more users, for reasons
a bigger server does not fix:

- **Blocking is per address.** When a censor blocks an entry's address, everyone on it loses the
  service. One entry means 100 % of users at once.
- **Bandwidth, not CPU, runs out first.** A VPS port is 100 Mbit/s to 1 Gbit/s, often with a
  monthly cap (this repository's entry: 100 Mbit/s and 10 TB a month, for every user). Xray with
  Reality needs little CPU; a larger server sits behind the same port.
- **One exit is a single point of failure** for everything that leaves the country, and for DNS.

How large VPN services handle this: **many small edge nodes, one control plane, and clients that
know every node** (a subscription URL listing all entries, so the app switches by itself). Nodes
are created from an API, configured by the same code, and replaced, not repaired, when blocked.
Administrators reach them over a private network or an access proxy, with short-lived
credentials, and rarely log in at all: changes go through a pipeline.

The goal here is not a commercial service but **proof that this repository can run a fleet**, in
the Hyper-V lab, **with no manual server setup**: no OS installs, no checkpoint resets, no clicks.

What carries over: the generator (ADR 0013), idempotent roles, the management tunnel (ADR 0001),
monitoring (ADR 0005), and `lab-build`, which builds from zero and passes a real client
(runbooks 15, 16). What the lab does by hand today: each VM was installed from an ISO, and every
from-zero build starts with the owner restoring two checkpoints as administrator (~10 minutes).

## Options

### Panel and users

- **A. 3x-ui on every node, users from one list pushed to every entry by our own code.** Keeps the
  existing stack and fits 512 MB nodes. Cost: the sync, the subscription service and multi-node
  user management are ours to write and maintain; the 2026-11-22 outage came from panels syncing
  each other.
- **B. Remnawave: one panel, a node agent with Xray on every node, subscriptions built in.** Made
  for exactly this and widely used. Cost: the panel needs 2 GB minimum (4 GB recommended), nodes
  1 GB minimum by its docs, and both run in Docker; it handles Xray protocols (VLESS + Reality),
  not WireGuard users.

**Chosen: B for the fleet, as a hybrid.** The existing pair stays on 3x-ui with its WireGuard
users and 512 MB entry; nothing about it changes. 3x-ui was chosen for memory on 512 MB servers;
a fleet is a different trade: a few hundred MB more per node buys a purpose-built control plane
instead of one we would write.

### Creating the machines

- **A. Terraform (or OpenTofu) for every platform, Ansible configures.** In the lab: the Hyper-V
  provider (`taliesins/hyperv`) creates VMs from Debian 13's `genericcloud` image (converted once
  to VHDX), with cloud-init settings on a small NoCloud ISO. In a cloud: the provider's own
  Terraform provider, same module interface. A rebuild is `destroy` + `apply`.
- **B. PowerShell for the lab, Terraform only for clouds.** Two ways to create a node; the lab
  proves nothing about the cloud path.
- **C. Packer images + Terraform.** Faster boots; one more tool and an image pipeline. Cloud
  images with cloud-init already are a template.

**Chosen: A.**

### Management access

- **A. The management WireGuard network, joined at first boot.** cloud-init brings each node onto
  `wg-mgmt` before anything else; SSH, the node agent's API, metrics and backups listen only
  there.
- **B. An access proxy** (Teleport, Cloudflare Access, Boundary): no inbound port at all, SSO and
  session recording. Strongest, but one more service (Teleport ~1–2 GB) for a lab proof.
- **C. Public SSH with a key, closed later** (what ADR 0013 does for a new owner): the node is
  exposed until the first Ansible run.

**Chosen: A, plus short-lived SSH certificates** (below). B stays a later option.

## Decision (proposed)

```
                     control node (lab: VM, 2 GB; real: a small VPS abroad)
                     Remnawave panel + subscription page · Prometheus + Alertmanager
                        │  wg-mgmt (panel → node agents, Ansible, metrics)
          ┌─────────────┼──────────────────────┐
     entry nodes (N)                       exit nodes (M)
     Remnawave node (Xray)  ── relay ──►   Remnawave node (Xray) → global internet
     VLESS + Reality, a domestic name      Reality relay inbound, WARP
          ▲
     users: one subscription link listing every entry
```

Production stays one entry and one exit on 3x-ui. Every step must show **0 changes on both
servers** in the CI plan job, as in ADR 0013.

1. **Spike: Remnawave in the lab (go / no-go).** A panel and three nodes (1 entry, 2 exits) by
   hand from its docs, to answer before anything is automated:
   - **Can an entry node relay to exit nodes?** The entry's Xray needs relay outbounds to every
     exit behind a balancer with health checks; Remnawave nodes take custom Xray config profiles,
     so it looks possible but is not verified. If it cannot, the fleet would be independent
     single-hop nodes, which is weaker in a censored country: **stop and revisit option A**.
   - Real memory of a node at idle and under a client's load (the docs say 1 GB minimum; is a
     cheaper 512 MB entry possible?).
   - Can the node agent's API listen on the tunnel address only?
   - What the panel exposes for automation (API for nodes, hosts, users; Prometheus metrics).
2. **Terraform builds the lab** (`terraform/lab-hyperv/`).
   - One-time on the PC (owner, admin): a dedicated local account for Terraform, **not** an
     administrator, member only of "Hyper-V Administrators" and "Remote Management Users", its
     random password in the vault; WinRM listening only on the WSL adapter's address, the
     firewall allowing only WSL's subnet (WSL uses NAT here: Windows is `172.31.240.1` from
     inside, not `localhost`); the Debian 13 cloud image downloaded, checksum checked, converted.
   - First check: whether every provider operation (copying disks, building the cloud-init ISO,
     creating folders) works without administrator rights. If not, the account gets write access
     to the lab folders only, never administrator.
   - `terraform apply` creates the VMs with fixed LAN addresses and, through cloud-init, the
     `ops` user and the node's `wg-mgmt` peer; it writes the inventory's hosts file. `destroy`
     removes them, disks included.
   - The existing 1 + 1 `lab-build` switches to it first. **Done when:** a from-zero build runs
     with no manual step, and the checkpoints and ISO installs are retired.
3. **Ansible roles for the fleet:** `remnawave_panel` (control node: panel, its database,
   subscription page behind nginx with a real certificate) and `remnawave_node` (pinned image
   digest, agent API on `wg-mgmt` only, firewall). Nodes and their Xray profiles are registered
   through the panel's API from the inventory, so the panel's structure is code, as ADR 0011 did
   for 3x-ui. Users stay the panel's (and later a bot's), as today.
4. **Access: WireGuard plus short-lived SSH certificates.**
   - `wg-mgmt` across the fleet, hub on the control node, addresses from each node's index, keys
     generated per node and kept in the vault.
   - **SSH certificate authority:** nodes trust a CA key instead of copied public keys. The owner
     signs a certificate valid for a working day; the CI runner gets one per job. No
     `authorized_keys` to manage; access expires by itself.
   - **No routine logins:** nodes change only through the pipeline; a broken node is replaced.
   - **Fallback for entries in a censored country:** if a node's tunnel is down (WireGuard can be
     throttled across the border), Ansible reaches it over public SSH, key or certificate only, and
     an alert fires on a stale tunnel handshake.
5. **One command proves it: `fleet-build`** (`scripts/fleet-build.sh`, run from the owner's
   everyday WSL, which holds the Terraform account; the CI runner never does, see
   "Consequences"):
   1. `terraform apply`: control node, 2 entries, 2 exits (about 6 GB of the PC's memory, only
      during a run; the PC has 32 GB);
   2. Ansible, then a second run with 0 changes;
   3. **no public management port** on any node (an outside port scan from the runner);
   4. a client through each entry, from its subscription;
   5. **exit failure:** one exit powered off; clients still get through the other;
   6. **entry "blocked":** one entry destroyed and recreated with a new address; a client using
      only its subscription gets through;
   7. `terraform destroy`.
6. **A cloud module, written and validated, never applied** (`terraform/cloud-<provider>/`):
   same inputs and outputs as the lab module, so Ansible and the tests do not change. The lint
   workflow runs `terraform validate` and a linter on it (no account, no cost). Applying it
   creates servers billed by the hour; that is a manual decision per run, and none is planned
   (owner, 2026-12-01). The docs say "never applied" until one happens.

## Consequences

- **Easier:** no more manual lab resets, for any build; adding capacity or replacing a blocked
  entry is one command; users never handle configs after the first subscription link; the fleet
  tests show failover, not just a build.
- **Harder:** two stacks to keep current (3x-ui on the pair, Remnawave on the fleet); Docker on
  fleet nodes; Terraform and its state file (local, git-ignored); a Postgres database on the
  control node that needs backups and the restore drill like the panels do.
- **Memory:** fleet nodes cost more than the 512 MB entry (1 GB by Remnawave's docs; the spike
  measures it). The control node needs 2–4 GB.
- **New trust:** the Terraform account is in "Hyper-V Administrators", which is close to
  administrator on the PC (it can attach any disk to a VM). It is kept away from CI: all WSL
  distros share one network, so the CI distro could reach WinRM, and the only barrier is that the
  account's password never enters the CI distro. The from-zero tests therefore start from the
  owner's WSL, not from a pull request. It replaces today's administrator elevation for lab
  resets with a narrower account. The SSH CA key is as sensitive as root on every node: vault
  only.
- **Watch:** the balancer must not move a running session between exits (sites see a new
  address); the subscription page is public and must never list another person's entries; the
  control node is a single point of failure for changes (not for traffic: nodes keep serving if
  the panel is down, which the spike checks).
- **Not in the fleet:** WireGuard users. They stay on the existing pair. A WireGuard node group
  for regions where WireGuard is untouched (one shared server identity behind a DNS name) is a
  possible later addition, outside the panel.

## Settled with the owner (2026-12-01)

1. **Terraform runs from the owner's WSL only**, with the dedicated account above; the CI runner
   gets no Hyper-V access.
2. **Lab addresses:** 192.168.0.80–99 for the fleet (the lab pair keeps .71–.72, the CI option
   .73); the router's DHCP pool must not cover them.
3. **No paid cloud run for now:** the cloud module is written and validated only.

Sources: Remnawave requirements and node install (docs.rw), the Hyper-V Terraform provider
(github.com/taliesins/terraform-provider-hyperv), Debian's cloud images (cloud.debian.org).
