# ADR 0013: one-command setup for a new owner

**Status:** accepted 2026-12-01; **goal reached 2026-12-01** (PRs #2–#6): `lab-build` with setup
`fresh` turns two empty VMs into a working chain with the generator alone, none of the owner's
data, and a real client passes (roadmap E, the part after milestone 1). Revised before
acceptance: the generator is a playbook, a private settings repository is a later option, and the
design left the group-specific playbook files. Corrected during step 1 (same day): design that
other hosts read lives in playbook-level `group_vars/all/`, not in role defaults (see "Where the
design lives").

## Context

Milestone 1 (ADR 0011, runbook 15) proved the code alone builds the two-hop VPN: two empty Debian 13
VMs become the working chain in one run, and CI repeats that on every request (runbook 16). But the
run only works **with this repository's own settings**. Someone who forks it today has to:

- write a vault by hand (`vault.example.yml` lists 5 of the 12 secrets the code reads);
- replace the owner's inventory, SSH keys and server addresses;
- understand which settings are personal and which are the design. Personal settings are mixed into
  the shared files: `group_vars/all/main.yml` holds the owner's SSH keys;
  `host_vars/s1-msk.yml` / `s2-lt.yml` hold history (the former wg-easy port, 13 hand-picked UDP
  ports, Docker removal lists); the relay list, the DoH domain, the Telegram bot and the ntfy topic
  are in the vault and required.

Goal (the plan's "done when"): **two SSH addresses and an optional domain in, a working two-hop VPN
plus the first user's QR code out**, with nothing edited by hand, and CI proving it without the
owner's vault.

Constraints:

- **The owner's production must not change.** Restructuring is allowed only if both servers show 0
  changes in `--check` afterwards (the CI plan job does exactly this on the pull request).
- **One machine to run it from**, Linux or WSL with Ansible. No Docker, no cloud accounts.
- **Small servers:** 512 MB entry, 1 GB exit (the roles already fit; no new services).
- **The repository is public.** Generated secrets must never be committed by default.
- **Ansible's variable precedence** (low to high, the levels that matter here): role defaults,
  inventory `group_vars/all`, playbook `group_vars/all`, inventory `group_vars/<group>`, playbook
  `group_vars/<group>`, inventory `host_vars`, playbook `host_vars`. So anything in the
  playbook-level `ansible/group_vars/` (today: the owner's keys in `all`, the chain's whole design
  in `xray_entry` / `xray_exit`) beats the same group in any inventory: a second setup could change
  it only per host. Only **role defaults** sit below every inventory, and playbook
  `group_vars/all` sits below every inventory level except the inventory's own `all`.
- **Role defaults are invisible to other hosts.** `hostvars[<host>]` carries the inventory and
  `group_vars` levels only. The entry server reads the exit's inbounds, address and domain, and
  every tunnel peer builds the others' endpoints from `wg_mgmt_port`, all through `hostvars`.
  Found in step 1: with those values in role defaults, the entry failed and both servers' tunnel
  configs would have changed (the `--check` comparison caught it before anything was applied).

### Where a new setup's settings live

- **A. One inventory directory per setup** (`ansible/inventories/<name>/`: hosts, group/host vars,
  vault), with the design shared (playbook `group_vars/all/` and role defaults, see step 1) and
  no group-specific playbook `group_vars`. Runs select
  the setup with `-i`. The usual Ansible layout for one code base and several environments.
  Pros: several setups side by side (home, CI's throwaway one, a friend's); any setup can override
  any design value at any level; the owner's setup cannot be overwritten by the generator; CI can
  test the generator next to the real inventory.
  Cons: a one-time move of files; the design is in two kinds of place instead of two group
  files.
- **A'. As A, but the design stays in playbook-level `group_vars`** (the first draft). Rejected: an
  inventory could not override it (precedence above).
- **B. The generator rewrites the repository's own files** (for a fork).
  Pros: no restructuring. Cons: it cannot run in this repository without destroying the owner's
  settings, so CI cannot prove it; a fork that pulls updates later gets merge conflicts in every
  personal file.
- **C. Code public, each owner's settings in their own private repository** (the roles as a
  collection or submodule). Pros: the owner's ports, settings and history stop being public; the
  cleanest separation. Cons: two repositories and CI across both; the real, working setup is
  part of this public repository's value as a portfolio (addresses and secrets are already kept
  out). Not now; A makes it a small step later (the inventory directory is what would move).

### Management access for a new owner

- **Public SSH, key only** (as the lab: `firewall_ssh_public: true`, root login closed after the
  first run, `ops` with the owner's key).
- **The management tunnel** (ADR 0001, stage B: SSH only through wg-mgmt). Needs a WireGuard peer on
  the owner's PC configured by hand, and a mistake locks them out (the dead-man switch helps, but
  only a person can confirm).

### Certificates

Several services need a certificate clients trust: both panels (HTTPS), the exit's DNS-over-TLS,
-HTTPS and -QUIC (AdGuard), and the decoy site. Self-signed certificates (the lab's
`*_selfsigned_if_missing`) are not an option outside the lab: phones reject a self-signed DNS
server. A public certificate can come two ways, and the owner's servers already use both:

- **A domain name per server**, created by the owner before setup (an A record each, e.g.
  `entry.<domain>` and `exit.<domain>`). Server 2 works this way. Lifetime 90 days.
- **A certificate for the server's IP address** from Let's Encrypt (the short-lived profile, 6
  days), as the 3x-ui install script offers. Server 1 works this way. Needs no domain or DNS.

Lessons from the 2026-11-22 certificate postmortem apply to both: one ACME client per server (two
clients fought over port 80 for 8 months); every service that reads the certificate must be
reloaded after a renewal (3x-ui and AdGuard read it only at start); and a renewal that restarts
x-ui also restarts Xray, cutting users off for a few seconds, so it must happen at night.

What an IP certificate cannot do:
- **Android's Private DNS** (system DNS-over-TLS) takes only a host name, not an address, so
  Android users need a domain for it. DNS-over-HTTPS by URL (browsers, iOS profiles, apps) works
  with an address.
- **Reality's camouflage name** must be a host name. Without a domain the exit's relay uses a
  public site, as the entry's Reality already does.
- **Renewal every few days:** a failed renewal is an outage within days, not months; the existing
  `shortlived` certificate alert (runbook 07) covers it.

## Decision

**A, one inventory directory per setup**, built in this order (each step its own pull request, each
checked by the CI plan job: 0 changes on both servers):

1. **Split design from person.**
   - **Where the design lives.** Design that other hosts read goes to playbook-level
     `ansible/group_vars/all/`: the chain (`chain.yml`: inbounds, routing and camouflage of the
     entry and the exit, each host's place in the chain from its group) and the tunnel
     (`wg_mgmt.yml`). Design that only its own role uses goes to that role's defaults (the admin
     user, the SSH port, whether root may log in). Nothing stays in group-specific playbook files
     (`xray_entry.yml`, `xray_exit.yml`), so every inventory group file and host file overrides
     the design. The one rule for inventories: their own `group_vars/all` cannot override design
     names, so it holds only values the design does not set (SSH keys, connection settings).
   - Everything else moves to `ansible/inventories/home/`: the hosts file, the 7 host_vars, the
     vault, the lab's settings, and small group files that say which hosts are the entry and the
     exit (`xui_role`) plus the owner's values from the appendix (SSH keys, panel ports, historic
     names). Connection settings (`ansible_user`) are inventory settings and move there too.
   - `ansible.cfg` points at `inventories/home`, so existing commands keep working unchanged.
2. **Certificates from code** (new role, both servers), always from a public CA:
   - `--domain <domain>`: certificates for `entry.<domain>` and `exit.<domain>`; the generator first
     checks both names resolve to the given addresses and stops otherwise;
   - no domain: IP-address certificates (short-lived profile).
   One ACME client (acme.sh, which supports both kinds), issuing through the decoy's nginx where it
   holds port 80 and standalone otherwise; one deploy hook that restarts every reader (x-ui,
   AdGuard, nginx) at night, never during the day. The exit's DNS services, the decoy site and the
   panels then run in both modes; only the limits above differ.
3. **Make the personal parts optional**, each off unless its setting exists:
   | Part | Off means | On with |
   |---|---|---|
   | Telegram bot (users, alerts) | users from the panel; alerts only in Grafana | bot token + chat id |
   | ntfy watcher | none | topic |
   | Monitoring stack on the exit | node exporter only | `--monitoring` (needs the 1 GB exit) |
   | Relay list (sites that should leave through Russia) | empty: everything leaves through the exit | a list in the inventory |
   | Management tunnel | public SSH, key only | ADR 0001 / 0003 stage B, after setup |
4. **The generator: a playbook, `setup.yml`**, run on the owner's machine (`hosts: localhost`),
   behind a one-line wrapper:
   `scripts/new-homelab.sh <name> --entry <ip> --exit <ip> [--domain <domain>]`. A playbook rather
   than a shell script because its work is Ansible's own (templates, generated secrets,
   `ansible-vault`, running playbooks), the same lint covers it, and it can run again safely: it
   fills in what is missing and never overwrites an existing inventory or secret. It:
   - checks it can log in as root with a key on both, and that both run Debian 13;
   - writes `inventories/<name>/` from templates (hosts, the two host_vars, the owner's public key);
   - generates the vault password (`~/.ansible/<name>-vault-pass`, mode 600) and an encrypted vault
     with what the chosen parts need; it asks for nothing it can generate;
   - runs `site.yml` against the new inventory as root, then again as `ops` (closes root's login),
     as runbook 15 does;
   - prints the panel links and logins (from the servers' `/root/.homelab/`) and the first user's
     VLESS link and WireGuard QR code, and where all of them are stored.
   `inventories/*/` is ignored by git except `home/` and `example/`; the owner decides to commit
   their own (vault encrypted), as this repository does.
5. **CI proves it:** `lab-build` gets a `fresh` choice that runs the generator against the lab VMs
   into a throwaway inventory, with no access to the owner's vault, then the same client test.
   The lab VMs have private addresses, so no public CA can issue for them: there the role falls
   back to self-signed (lab only, as today). Real issuance needs no separate proof (decided
   2026-12-01): Let's Encrypt for a domain and for an IP address already runs on the owner's two
   servers with acme.sh; the role's IP mode runs on Server 1 (adopted), and its domain mode first
   runs when Server 2 moves to the role.
6. **README:** "Set it up yourself": requirements, the one command, what comes out, what to switch
   on later.

**Public SSH (key only) is the default**; the tunnel stays a documented later step. **Certificates
are always public:** a domain if the owner has one (recommended, needed for Android's Private DNS),
otherwise IP certificates; self-signed only in the lab.

Not in scope: other operating systems than Debian 13, more than one entry or exit, a button app
(the roadmap keeps it as a later idea), and moving the owner's servers onto the generator.

## Consequences

- Easier: a stranger needs two fresh VPSes and one command; the owner can stand up a throwaway copy
  next to production; CI proves the generator, not just the owner's settings; the design files
  become readable on their own (no history mixed in).
- Harder: the design is in two places (shared `group_vars/all/` for what hosts read from each
  other, role defaults for the rest); an inventory's `group_vars/all` cannot override design
  names (a check for that belongs in the lint workflow); two inventories can
  drift apart, so the CI `fresh` build is the guard; the owner's `host_vars` keep their history
  (ports, removal lists) on purpose, since changing them would touch production.
- Watch: Ansible's precedence after the move (step 1's pull request must show 0 changes on both
  servers, and a `lab-build` must stay green); a value an inventory sets for `all` now beats the
  design, so inventories set design values per group or host only when they mean to; issuing needs port 80 reachable on both servers (the
  firewall role opens it when the certificate role is on); generated secrets must never land in git (the lint workflow's
  `scripts/check-vault-encrypted.sh` already fails on any unencrypted `vault.yml`, wherever it is).

## Appendix: what moves out of the design (surveyed 2026-12-01)

Step 1 moves every value below **unchanged** into `inventories/home/`, so both servers see 0
changes. Where the design needs a value for a new setup, the right-hand column says what the role
default becomes (steps 2 to 4). Everything under "stays design" stays shared: in
`ansible/group_vars/all/` where other hosts read it, otherwise in role defaults.

### 1. Whole files that move to `inventories/home/`

| Now | What it holds |
|---|---|
| `inventory/hosts.yml` | the owner's hosts (`s1-msk`, `s2-lt`, `vm-staging`, `vm-entry`, `vm-exit`, `vm-ctl`, `win-home`) and their groups (`vps`, `staging`, `lab`, `home`, `wg_external`, `wg_mgmt`); `xray_entry` / `xray_exit` / `edge` membership |
| `host_vars/*.yml` (7 files) | everything per host: tunnel addresses and public keys, firewall ports, which roles are on, monitoring probes, history (below) |
| `group_vars/all/vault.yml` | all 12 secrets: both public IPs, both domains, tunnel private keys, Telegram bot token and chat id, ntfy topic, both bot API tokens for 3x-ui, Grafana password, the relay list |
| `group_vars/lab.yml` | the lab's own settings (its LAN is the management network, no dead-man switch, WARP test) |

The lab moves with the rest: its addresses are the owner's LAN. A new owner's lab, if any, is their
own inventory; CI's `fresh` build makes a throwaway one.

### 2. Personal values inside shared files

| File, setting | Owner's value | New setup gets |
|---|---|---|
| `group_vars/all/main.yml`, `admin_ssh_public_keys` | the PC's key and the CI runner's key | the generator writes the owner's key |
| `group_vars/xray_entry.yml`, `xui_relay_domains` | the hand-made relay list (vault) | empty by default (the block list still relays) |
| same, `xui_relay_tag` | `xhttptest-rurelay` (historic name) | `relay` (already the role default) |
| same, `xui_dns_client_id` | `srv1-moscow` | `entry` |
| same, `xui_panel_port` | 6902 | a random port, generated once |
| `group_vars/xray_exit.yml`, `relay_client` | `rurelay` | `relay` |
| same, `xui_panel_port` | 6903 | a random port, generated once |
| `roles/adguard/defaults`, `adguard_client_ids` | `[srv1-moscow]` | derived from the entry's `xui_dns_client_id` |
| `roles/recovery_kit/defaults`, `kit_drive_folder` | `homelab-recovery-kit-2` | the kit is optional (off unless set) |
| `roles/gha_runner/defaults`, `gha_runner_repo_url` | this repository | the owner's fork (CI is optional) |

### 3. The owner's host names written into design code

These work only because the servers are called `s1-msk` and `s2-lt`. They change to "the host in
group `xray_entry` / `xray_exit`" (the owner's names stay, so metrics and dashboards keep theirs):

- `roles/monitoring/files/homelab-rules.yml`: the "blocked in Russia" alerts name `s1-msk` / `s2-lt`
  in their expressions (becomes a template);
- `roles/grafana/files/dashboards/homelab-overview.json`: panels filter on both names and on the
  relay client `rurelay`;
- `roles/grafana/defaults`: Prometheus at `hostvars['s2-lt']`;
- `roles/reach_bot/defaults` and `files/homelab-reach-bot.py`: the two servers by name, their
  domains and API tokens from the vault;
- `.github/workflows/plan.yml`, `deploy.yml`, `ansible/access.yml`: the host list.

### 4. History that stays the owner's only (never a default)

Server 1's 13 hand-picked WireGuard UDP ports; Server 2's port 51820 (former wg-easy users), its
list of disabled services and removed Docker packages, and the extra relay name `www.ya.ru` (3 old
clients, on hold); `zram_enabled: false` on Server 1; `vm-staging` (a restored copy of Server 2)
as a whole. A new setup gets the design instead: one UDP range for bot-made users, nothing to
remove, zram on the 512 MB entry.

### 5. Owner's tooling outside Ansible (unchanged in step 1)

The CI and backup scripts name the owner's addresses and repository: `lab-build.yml`,
`scripts/lab-client-test.sh` and `homelab-vms/lab-vm-init.sh` (lab addresses);
`scripts/ci-bootstrap.sh`, `scripts/ci-health.py`, `scripts/Backup-Vps.ps1` (tunnel addresses);
the repository guard in the workflows and `scripts/Stop-Ci.ps1`. The generator needs none of them;
they read the inventory later if a second owner wants CI too.

### Stays design (shared, for every setup)

The chain's shape and its defaults: the entry in Russia with Reality on 8443 (TCP) and an XHTTP
port, camouflaged as a popular Russian site; the exit with the relay inbound (camouflaged as its
own decoy site) and 8443 through WARP; Russia's block list plus Facebook/Telegram addresses
relayed; DNS through the exit's AdGuard with a public fallback; the reachability site list; the
admin user `ops`; the management tunnel's port and prefix; the firewall's management-only panel
ports and the dead-man switch.
