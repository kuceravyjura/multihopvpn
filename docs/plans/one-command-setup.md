# Plan: one-command setup for a new owner (roadmap E, ADR 0013)

**Goal:** two SSH addresses and an optional domain in; a working two-hop VPN plus the first
user's QR code out, with nothing edited by hand, and CI proving it without the owner's vault.

**Rule for every step:** its own pull request; the CI plan job must show **0 changes on both
servers** unless the step says otherwise (and then the change is explained and approved first);
`lab-build` stays green.

| Step | What | Status |
|---|---|---|
| 1 | Split design from the owner's settings (`inventories/home/`) | **done** 2026-12-01 (PR #2, 0 changes) |
| 2 | Certificates from code (role `certs`) | **in progress**: role works on the lab |
| 3 | Personal parts optional; no owner host names in design code | to do |
| 4 | The generator (`setup.yml` + one-line wrapper) | to do |
| 5 | CI proves the generator (`lab-build` "fresh") | to do |
| 6 | README: "Set it up yourself" | to do |

## Step 2: certificates from code

Done (branch `certs-role`):
- [x] Role `certs`: acme.sh 3.1.7 (pinned, checksum), modes `domain` / `ip` / `selfsigned`.
- [x] Renewal: acme.sh's cron; `homelab-cert-reload` reloads nginx at once, restarts x-ui and
      AdGuard at 04:30 the next night.
- [x] Readers take the role's paths: panel (then HTTPS; login file switches to https), AdGuard
      (template and existing configs), decoy site. Server 2 (certbot) unchanged.
- [x] Lab: self-signed through the role; all five endpoints serve it; second run 0 changes.
- [x] Runbook 17.
- [x] No separate proof of real issuance on a spare VPS (decided 2026-12-01): already running on
      both servers.

Remaining:
- [ ] `lab-build` from zero on the branch (VMs reset first).
- [ ] Server 1 adopts its IP certificate (merge + approved deploy): new reload script, acme.sh's
      after-renewal command points at it; one x-ui restart at 04:30 the next night. Not reissued.
- [ ] Port 80 open wherever the role issues (new setups: the generator writes it; Server 1 has it).
- [ ] An exit without a domain: decoy site and AdGuard on the IP certificate (AdGuard's
      `server_name` empty), the relay's Reality camouflage on a public site instead of its own
      decoy (a host name is required there). Android's Private DNS needs a domain (documented
      limit).
- [ ] Clean-ups, each only after asking: Server 1's never-issued old acme.sh entry for a former
      domain; Server 2's leftover acme.sh folders (no entries since 2026-11-22).
- [ ] Later, its own change: Server 2 from certbot to the role (the domain mode's first real run;
      AdGuard, panel and decoy then restart at night after renewals as today).

## Step 3: personal parts optional

Each off unless its setting exists, so a new setup builds without them:
- [x] Relay list: empty by default (Russia's block list still relays). Done in step 1.
- [ ] Telegram bot (users, `/check`, alerts): off without token + chat id; users then come from
      the panel, alerts show in Grafana only.
- [ ] ntfy watcher: off without a topic.
- [ ] Monitoring stack on the exit (Prometheus, Alertmanager, blackbox): optional, needs the
      1 GB exit; node exporter stays.
- [ ] Recovery kit, CI runner: the owner's tooling, off by default.
- [ ] Management tunnel: public SSH with a key only is the default; the tunnel is a documented
      later step (ADR 0001 / 0003 stage B).
- [ ] Design code that names the owner's servers (`s1-msk`, `s2-lt`) refers to "the host in
      group `xray_entry` / `xray_exit`" instead: alert rules (become a template), Grafana's
      dashboard and Prometheus address, the reachability bot, the plan/deploy workflows'
      host lists, `access.yml`. The owner's names stay, so metrics keep their labels.
- [ ] Lint check: an inventory's `group_vars/all` sets no design name (that level cannot override
      the design).
- [ ] `vault.example.yml` lists every secret the code reads, marked required or optional.

## Step 4: the generator

`scripts/new-homelab.sh <name> --entry <ip> --exit <ip> [--domain <domain>]` runs the playbook
`setup.yml` on the owner's machine:
- [ ] Checks: root login with a key on both, Debian 13 on both; with `--domain`, that
      `entry.<domain>` and `exit.<domain>` resolve to the given addresses.
- [ ] Writes `inventories/<name>/` from templates: hosts (groups `xray_entry`, `xray_exit`),
      the two host_vars (firewall ports incl. 80, certificate mode), the owner's public key,
      random panel ports.
- [ ] Generates the vault password (`~/.ansible/<name>-vault-pass`, 0600) and an encrypted vault
      with what the chosen parts need; asks for nothing it can generate.
- [ ] Runs `site.yml` as root, then as `ops` (closes root's login).
- [ ] Prints panel links and logins (from `/root/.homelab/`), the first user's VLESS link and
      WireGuard QR code, and where they are stored.
- [ ] Safe to run again: fills in what is missing, never overwrites an inventory or a secret.
- [ ] `inventories/*/` ignored by git except `home/` and `example/`; `inventories/example/`
      shows the layout.

## Step 5: CI proves it

- [ ] `lab-build` input `fresh`: the generator against the reset lab VMs into a throwaway
      inventory, without the owner's vault; certificates self-signed (private addresses); then
      the second run and the real client test as today.

## Step 6: README

- [ ] "Set it up yourself": requirements (two Debian 13 VPS, 512 MB / 1 GB, a Linux or WSL
      machine with Ansible), the one command, what comes out, what to switch on later (domain,
      bot, monitoring, tunnel).

**Done when** (the plan page's roadmap E): CI turns two empty VMs into a working two-hop VPN with
no manual steps and none of the owner's data.
