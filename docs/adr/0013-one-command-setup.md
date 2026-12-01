# ADR 0013: one-command setup for a new owner

**Status:** proposed 2026-12-01 (roadmap E, the part after milestone 1).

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
- **Ansible's variable precedence.** Playbook-level `group_vars/all` beats inventory-level
  `group_vars/all`, so a second setup cannot override the owner's `all` values just by bringing its
  own inventory. It can override them from an inventory-level group that is not `all`, or the
  owner's values must move out of the playbook level.

### Where a new setup's settings live

- **A. One inventory directory per setup** (`ansible/inventories/<name>/`: hosts, group/host vars,
  vault). The repository's `group_vars` keep only the design (defaults that work for anyone); the
  owner's personal values move to `inventories/home/`. Runs select the setup with `-i`.
  Pros: several setups side by side (home, CI's throwaway one, a friend's); the owner's setup
  cannot be overwritten by the generator; CI can test the generator next to the real inventory.
  Cons: a one-time move of files (`-i inventories/home` everywhere: workflows, runbooks, scripts).
- **B. The generator rewrites the repository's own files** (for a fork).
  Pros: no restructuring. Cons: it cannot run in this repository without destroying the owner's
  settings, so CI cannot prove it; a fork that pulls updates later gets merge conflicts in every
  personal file.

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

1. **Split design from person.** New `ansible/inventories/home/` with the current hosts file, the
   owner's host_vars, the vault and the personal parts of `group_vars/all` (SSH keys, alert targets).
   The playbook-level `group_vars` keep only what is true for any setup. Role defaults take the
   values that today only make sense because the vault has them (see the switches below).
   `ansible.cfg` keeps pointing at `inventories/home`, so existing commands keep working.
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
4. **The generator**, `scripts/new-homelab.sh <name> --entry <ip> --exit <ip> [--domain <domain>]`:
   - checks it can log in as root with a key on both, and that both run Debian 13;
   - writes `inventories/<name>/` from templates (hosts, the two host_vars, the owner's public key);
   - generates the vault password (`~/.ansible/<name>-vault-pass`, mode 600) and an encrypted vault
     with what the chosen parts need; it asks for nothing it can generate;
   - runs `site.yml` as root, then again as `ops` (closes root's login), as runbook 15 does;
   - prints the panel links and logins (from the servers' `/root/.homelab/`) and the first user's
     VLESS link and WireGuard QR code, and where all of them are stored.
   `inventories/*/` is ignored by git except `home/` and `example/`; the owner decides to commit
   their own (vault encrypted), as this repository does.
5. **CI proves it:** `lab-build` gets a `fresh` choice that runs the generator against the lab VMs
   into a throwaway inventory, with no access to the owner's vault, then the same client test.
   The lab VMs have private addresses, so no public CA can issue for them: there the role falls
   back to self-signed (lab only, as today). Real issuance is proven once per mode on a spare VPS.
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
- Harder: every command, workflow and runbook names `inventories/home` once; two inventories can
  drift apart, so the CI `fresh` build is the guard; the owner's `host_vars` keep their history
  (ports, removal lists) on purpose, since changing them would touch production.
- Watch: Ansible's precedence after the move (step 1's pull request must show 0 changes on both
  servers, and a `lab-build` must stay green); issuing needs port 80 reachable on both servers (the
  firewall role opens it when the certificate role is on); generated secrets must never land in git (the lint workflow's
  `scripts/check-vault-encrypted.sh` already fails on any unencrypted `vault.yml`, wherever it is).

## Appendix: what moves out of the design (surveyed 2026-12-01)

Step 1 moves every value below **unchanged**, so both servers see 0 changes. Where the design needs
a value for a new setup, the right-hand column says where it comes from later (steps 2 to 4).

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
