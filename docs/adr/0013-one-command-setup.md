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

### Without a domain

The owner's exit has a real domain for the decoy site, DNS-over-HTTPS/TLS/QUIC and the relay's
camouflage. The lab proves the same stack runs with a made-up name and self-signed certificates
(`decoy_selfsigned_if_missing`, `adguard_selfsigned_if_missing`), but phones reject a self-signed
DoT/DoH server, and a made-up name in Reality's server name is a fingerprint.

## Decision

**A, one inventory directory per setup**, built in this order (each step its own pull request, each
checked by the CI plan job: 0 changes on both servers):

1. **Split design from person.** New `ansible/inventories/home/` with the current hosts file, the
   owner's host_vars, the vault and the personal parts of `group_vars/all` (SSH keys, alert targets).
   The playbook-level `group_vars` keep only what is true for any setup. Role defaults take the
   values that today only make sense because the vault has them (see the switches below).
   `ansible.cfg` keeps pointing at `inventories/home`, so existing commands keep working.
2. **Make the personal parts optional**, each off unless its setting exists:
   | Part | Off means | On with |
   |---|---|---|
   | Domain | decoy site and DoT/DoH/DoQ off; AdGuard serves the VPN users only; relay camouflage uses a public site, as the entry's Reality already does | `--domain` (certificates by acme.sh, as on Server 2) |
   | Telegram bot (users, alerts) | users from the panel; alerts only in Grafana | bot token + chat id |
   | ntfy watcher | none | topic |
   | Monitoring stack on the exit | node exporter only | `--monitoring` (needs the 1 GB exit) |
   | Relay list (sites that should leave through Russia) | empty: everything leaves through the exit | a list in the inventory |
   | Management tunnel | public SSH, key only | ADR 0001 / 0003 stage B, after setup |
3. **The generator**, `scripts/new-homelab.sh <name> --entry <ip> --exit <ip> [--domain <name>]`:
   - checks it can log in as root with a key on both, and that both run Debian 13;
   - writes `inventories/<name>/` from templates (hosts, the two host_vars, the owner's public key);
   - generates the vault password (`~/.ansible/<name>-vault-pass`, mode 600) and an encrypted vault
     with what the chosen parts need; it asks for nothing it can generate;
   - runs `site.yml` as root, then again as `ops` (closes root's login), as runbook 15 does;
   - prints the panel links and logins (from the servers' `/root/.homelab/`) and the first user's
     VLESS link and WireGuard QR code, and where all of them are stored.
   `inventories/*/` is ignored by git except `home/` and `example/`; the owner decides to commit
   their own (vault encrypted), as this repository does.
4. **CI proves it:** `lab-build` gets a `fresh` choice that runs the generator against the lab VMs
   into a throwaway inventory, with no access to the owner's vault, then the same client test.
5. **README:** "Set it up yourself": requirements, the one command, what comes out, what to switch
   on later.

**Public SSH (key only) is the default**; the tunnel stays a documented later step. Without a domain
the DNS services that need a trusted certificate stay off rather than run self-signed.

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
  servers, and a `lab-build` must stay green); acme.sh with a new domain needs port 80 open on the
  exit during setup; generated secrets must never land in git (the lint workflow's
  `scripts/check-vault-encrypted.sh` already fails on any unencrypted `vault.yml`, wherever it is).
