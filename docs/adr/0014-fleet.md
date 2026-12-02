# ADR 0014: a fleet: Remnawave with N entries and M exits, created from code, proven in the lab

**Status:** accepted; steps 1–5 done 2026-12-02 (the fleet is built, secured and failover-tested in
the lab by one command), step 6 (a cloud module, validated only) open. Proposed 2026-12-01. Stack
chosen by the owner: **Remnawave for the fleet, 3x-ui stays on the existing pair** (hybrid); the
spike (step 2) confirmed it.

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
  provider (`taliesins/hyperv`) over WinRM. In a cloud: the provider's own Terraform provider,
  same module interface. A rebuild is `destroy` + `apply`.
- **B. PowerShell for the lab, Terraform for clouds,** both from the same node list and writing the
  same inventory. Two ways to create a node, kept honest by one interface.
- **C. Packer images + Terraform.** Faster boots; one more tool and an image pipeline. Cloud
  images with cloud-init already are a template.

**Chosen first: A. Changed to B on 2026-12-01**, after trying A on this PC:

- The Hyper-V provider has had no release since v1.2.1 (February 2024).
- It needs WinRM, a stored password and an account the CI distro can reach over the shared WSL
  network.
- Run as a non-administrator account (as intended), WinRM closed the provider's command shell,
  and Hyper-V's cmdlets refused the account over WinRM even with "Hyper-V Administrators" active
  in its token (WMI queries worked). Making it work meant administrator rights, which this design
  ruled out.

B needs none of that: the owner's own user joins "Hyper-V Administrators", the everyday WSL calls
`powershell.exe` through Windows interop, and the CI distro cannot (interop off): no network
port, no stored password, isolation from CI by construction.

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

1. **The lab builds itself from a cloud image** (`homelab-vms/New-LabFleet.ps1`). First, because
   it is needed whatever the spike decides.
   - One-time on the PC (owner, admin): the owner's user joins "Hyper-V Administrators" (by SID;
     this Windows is in Russian), then signs out and in. The home router's DHCP pool leaves
     .2–.99 free for fixed lab addresses.
   - The Debian 13 `genericcloud` image, SHA-512 checked against Debian's list, grown to 10 GiB and
     converted once to VHDX (`H:\Hyper-V\Lab\base\`).
   - Per VM, without elevation: a differencing disk on that base, a cloud-init seed ISO
     (hostname, fixed address on a MAC derived from it, root's keys from the inventory), Secure
     Boot with the Microsoft UEFI CA. The script refuses an address that already answers, and
     removes only VMs it made itself.
   - **Proven 2026-12-02** (one VM, 512 MB, no elevation): SSH answered 25 s after creation;
     cloud-init done with no errors from the seed ISO; fixed address and route as given; Secure
     Boot on; root by key only, password login off, no default user; disk grown to 10 GiB.
     Removed again with `-Remove`.
   - **The lab pair moved to it 2026-12-02:** `lab-pair.psd1`, `-Recreate` in 74 s for both;
     `lab-build` passed on it for `home` (build 7 min 42 s, was 14 min 42 s on the ISO-installed
     VMs) and `fresh` (6 min 56 s), second run only SSH hardening, client test passed.
   - Next: a node list (the same one the cloud module will take) and the inventory written from it;
     cloud-init may later bring up the node's `wg-fleet` peer (step 4 left it to the bootstrap run).
   - The existing 1 + 1 `lab-build` switches to it first. **Done when:** a from-zero build runs
     with no manual step, and the checkpoints and ISO installs are retired. **Done 2026-12-02:**
     the ISO-installed pair, its checkpoints and `lab-vm-init.sh` deleted.
2. **Spike: Remnawave in the lab (go / no-go).** A panel and three nodes (1 entry, 2 exits) on
   VMs from step 1, the panel set up from its docs, to answer before its roles are written:
   - **Can an entry node relay to exit nodes?** The entry's Xray needs relay outbounds to every
     exit behind a balancer with health checks; Remnawave nodes take custom Xray config profiles,
     so it looks possible but is not verified. If it cannot, the fleet would be independent
     single-hop nodes, which is weaker in a censored country: **stop and revisit option A**.
   - Real memory of a node at idle and under a client's load (the docs say 1 GB minimum; is a
     cheaper 512 MB entry possible?).
   - Can the node agent's API listen on the tunnel address only?
   - What the panel exposes for automation (API for nodes, hosts, users; Prometheus metrics).
   - **Done 2026-12-02: go** ([test log](../tests/2026-12-02-remnawave-spike.md)). The entry relays
     to two exits through a `leastPing` balancer; one exit off costs one request and recovers in
     15 s; both off stops all traffic (so it really goes through them); nodes keep serving with
     the panel down. Nodes need 1 GB (a 512 MB entry is not realistic); the node agent listens on
     all addresses, so the firewall closes its port; automation needs an API token, bootstrapped
     once with the admin login.
3. **Ansible roles for the fleet:** `remnawave_panel` (control node: panel, its database,
   subscription page behind nginx with a real certificate) and `remnawave_node` (pinned image
   digest, agent API on `wg-mgmt` only, firewall). Nodes and their Xray profiles are registered
   through the panel's API from the inventory, so the panel's structure is code, as ADR 0011 did
   for 3x-ui. Users stay the panel's (and later a bot's), as today.
   - **Done 2026-12-02** ([runbook 18](../runbooks/18-fleet-lab.md)): `fleet.yml` with roles
     `remnawave_panel`, `remnawave_node`, `docker_host`. From four empty VMs: build 20 min 49 s,
     second run only SSH hardening, `--check` 0 changes, client 5/5 from the subscription; agent
     and relay ports closed to everyone but the panel and the entries. Left for later: the public
     subscription page behind nginx with a certificate.
4. **Access: WireGuard plus short-lived SSH certificates.**
   - `wg-fleet` across the fleet, hub on the control node, addresses from each node's index, keys
     generated per node and kept in the vault.
   - **SSH certificate authority:** nodes trust a CA key instead of copied public keys. The owner
     signs a certificate valid for a working day; the CI runner gets one per job. No
     `authorized_keys` to manage; access expires by itself.
   - **No routine logins:** nodes change only through the pipeline; a broken node is replaced.
   - **Fallback for entries in a censored country:** if a node's tunnel is down (WireGuard can be
     throttled across the border), Ansible reaches it over public SSH, key or certificate only, and
     an alert fires on a stale tunnel handshake.
   - **Done 2026-12-02** ([runbook 18](../runbooks/18-fleet-lab.md)), with three changes from the
     plan above:
     - **Node keys never leave the node** (not the vault): a node makes its own WireGuard key and
       Ansible reads back only the public half, so adding a node needs no vault edit. Only the
       hub's key is in the vault, so the controller's side survives a panel rebuild.
     - **A bastion, not a routed hub:** the controller (the owner's WSL) peers with the panel only
       and reaches the nodes by SSH `ProxyJump` through it. Nothing forwards IP traffic (Docker's
       forward policy is DROP anyway), and only the panel listens on UDP.
     - **No public SSH fallback, entries included.** An SSH port next to a site on 443 tells a
       censor's probe that the host is an administered VPS, and a certificate does not stop an
       sshd bug before login (CVE-2024-6387). A node with a dead tunnel is replaced. If WireGuard
       is throttled for a whole country, the fix belongs in the tunnel (an obfuscated WireGuard
       such as AmneziaWG, or another port): later, with the stale-handshake alert.
     - Two CAs in the vault (`scripts/fleet-secrets-init.sh`): users (the owner's 8-hour
       certificate, `scripts/fleet-ssh-cert.sh`) and hosts (signed by Ansible on the controller;
       `known_hosts` trusts it for `10.98.0.*`, so a rebuild needs no `ssh-keygen -R`). The first
       run is a bootstrap as root over the LAN (`-e fleet_bootstrap=true`); the next one goes over
       the tunnel and closes everything else. Not yet: certificates for the CI runner (the fleet
       is not deployed by CI) and cloud-init bringing the tunnel up at first boot (the hub must
       learn a new key first; the cloud module will decide).
     - From four empty VMs: bootstrap 20 min 47 s, second run and `--check` 0 changes, client 5/5;
       from the LAN only 443 on the entry answers; a key without a certificate and root are
       refused.
5. **One command proves it: `fleet-build`** (`scripts/fleet-build.sh`, run from the owner's
   everyday WSL, which can drive Hyper-V; the CI runner cannot, see "Consequences"):
   1. `New-LabFleet.ps1`: control node, 2 entries, 2 exits (about 6 GB of the PC's memory, only
      during a run; the PC has 32 GB);
   2. Ansible, then a second run with 0 changes;
   3. **no public management port** on any node (an outside port scan from the runner);
   4. a client through each entry, from its subscription;
   5. **exit failure:** one exit powered off; clients still get through the other;
   6. **entry "blocked":** one entry destroyed and recreated with a new address; a client using
      only its subscription gets through;
   7. `New-LabFleet.ps1 -Remove` for every node.
   - **Done 2026-12-02: passed in 41 min 36 s** ([runbook 18](../runbooks/18-fleet-lab.md),
     section 5). Panel, 2 entries, 2 exits from zero; bootstrap 24 min 42 s, then the run over the
     tunnel and a run with 0 changes; from the LAN only 443 on the two entries answers; a client
     through each entry 5/5; with one exit powered off, both entries 5/5 through the other;
     `fleet-entry2` destroyed and rebuilt at a new address in 8 min 10 s (VM, bootstrap of that
     host alone, a normal run): the exits opened their relay port to the new address, the panel
     took its key and its new subscription address, and a client from the subscription got
     through it 5/5. The replaced host is bootstrapped by a host var (`fleet_bootstrap: true`
     from an extra inventory file), since the rest of the fleet no longer accepts root over the
     LAN. The port scan runs from the LAN, not from the CI runner (no runner reaches the lab).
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
  fleet nodes; the lab script and, for clouds, Terraform with its state file (local, git-ignored); a Postgres database on the
  control node that needs backups and the restore drill like the panels do.
- **Memory:** fleet nodes cost more than the 512 MB entry (1 GB by Remnawave's docs, confirmed
  by the spike: 375–408 MB used on a 1 GB node). The control node needs 2–4 GB.
- **New trust:** the owner's user joins "Hyper-V Administrators", which is close to administrator
  on the PC (it can attach any disk to a VM); the owner is an administrator already, so this
  only removes the elevation prompt for lab VMs. The CI distro cannot use it: Windows interop is
  off there, and there is no WinRM port or stored password to reach. The from-zero tests
  therefore start from the owner's WSL, not from a pull request. The SSH CA key is as sensitive as root on every node: vault
  only.
- **Watch:** the balancer must not move a running session between exits (sites see a new
  address); the subscription page is public and must never list another person's entries; the
  control node is a single point of failure for changes (not for traffic: nodes keep serving if
  the panel is down, which the spike checks).
- **Not in the fleet:** WireGuard users. They stay on the existing pair. A WireGuard node group
  for regions where WireGuard is untouched (one shared server identity behind a DNS name) is a
  possible later addition, outside the panel.

## Settled with the owner (2026-12-01)

1. **The lab is created from the owner's WSL only** (PowerShell through interop); the CI runner
   gets no Hyper-V access.
2. **Lab addresses:** 192.168.0.80–99 for the fleet (the lab pair keeps .71–.72, the CI option
   .73); the router's DHCP pool must not cover them.
3. **No paid cloud run for now:** the cloud module is written and validated only.

Sources: Remnawave requirements and node install (docs.rw), the Hyper-V Terraform provider
(github.com/taliesins/terraform-provider-hyperv), Debian's cloud images (cloud.debian.org).
