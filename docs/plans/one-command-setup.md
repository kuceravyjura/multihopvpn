# Plan: one-command setup for a new owner (roadmap E, ADR 0013)

**Status: goal reached 2026-12-01.** Left for later: the step 2 clean-ups and Server 2's move to
the `certs` role (below).

**Goal:** two SSH addresses and an optional domain in; a working two-hop VPN plus the first
user's QR code out, with nothing edited by hand, and CI proving it without the owner's vault.

**Testing:** builds from zero need the lab VMs reset by hand (admin, ~10 minutes each), so they
run in one batch at the end: `fresh` (the generator, no domain, none of the owner's data) and
`home` (the owner's lab settings). Until then each step is checked without a reset: `--check` on
both servers and a real run on the already-built lab.

**Rule for every step:** its own pull request; the CI plan job must show **0 changes on both
servers** unless the step says otherwise (and then the change is explained and approved first);
`lab-build` stays green.

| Step | What | Status |
|---|---|---|
| 1 | Split design from the owner's settings (`inventories/home/`) | **done** 2026-12-01 (PR #2, 0 changes) |
| 2 | Certificates from code (role `certs`) | **done** (PR #3, #4, #6); Server 1 adopted its IP certificate |
| 3 | Personal parts optional; no owner host names in design code | **done** (PR #4; bot, dashboard, `access.yml` stay the owner's) |
| 4 | The generator (`setup.yml` + one-line wrapper) | **done** (PR #4, #5) |
| 5 | CI proves the generator (`lab-build` "fresh") | **done**: batch test passed (below) |
| 6 | README: "Set it up yourself" | **done** |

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
- [x] Port 80 open wherever the role issues from a public CA (firewall adds it; Server 1 had it).
- [x] An exit without a domain: decoy site and AdGuard on the IP certificate (AdGuard's
      `server_name` empty), the entry dials and asks DNS of the exit by address, the relay's
      Reality camouflage on a public site (`xui_relay_public_target`; a host name is required
      there). Android's Private DNS needs a domain (documented limit). Code done; first built in
      the batch test (generator, no domain).
- [ ] Clean-ups, each only after asking: Server 1's never-issued old acme.sh entry for a former
      domain; Server 2's leftover acme.sh folders (no entries since 2026-11-22).
- [ ] Later, its own change: Server 2 from certbot to the role (the domain mode's first real run;
      AdGuard, panel and decoy then restart at night after renewals as today).

## Step 3: personal parts optional

Each off unless its setting exists, so a new setup builds without them:
- [x] Relay list: empty by default (Russia's block list still relays). Done in step 1.
- [x] Already optional before this plan: every extra role has its own switch, off by default
      (`monitoring_enabled`, `watcher_enabled`, `reach_enabled`, `reach_bot_enabled`,
      `blackbox_enabled`, `xui_exporter_enabled`, `geodata_enabled`, `adguard_enabled`,
      `decoy_enabled`). The generator decides which to turn on. Recovery kit and CI runner run
      only on the owner's PC (`home` play, `ci.yml`).
- [ ] Management tunnel: public SSH with a key only is the default; the tunnel is a documented
      later step (ADR 0001 / 0003 stage B).
- [x] Alert rules and Grafana's Prometheus address name "the first host of `xray_entry` /
      `xray_exit`" (identical for the owner: 0 changes).
- [ ] Still written for the owner's two servers (optional parts a new setup leaves off): the
      Telegram bot's panels and columns (`reach_bot`), Grafana's dashboard, `access.yml`, the
      plan/deploy workflows' host lists. Made generic when a second setup wants them.
- [x] Lint check `scripts/check-inventory-all.py`: an inventory's `group_vars/all` sets no design
      name (that level cannot override the design).
- [x] `vault.example.yml` lists every secret the code reads, marked required or optional.

## Step 4: the generator

`scripts/new-homelab.sh <name> --entry <ip> --exit <ip> [--domain <domain>]` runs the playbook
`setup.yml` on the owner's machine:
- [x] Checks: root login with a key on both, Debian 13 on both; with `--domain`, that
      `entry.<domain>` and `exit.<domain>` resolve to the given addresses.
- [x] Writes `inventories/<name>/` from templates: hosts (groups `xray_entry`, `xray_exit`),
      the two host_vars (firewall ports incl. 80, certificate mode), the owner's public key,
      random panel ports.
- [x] Generates the vault password (`~/.ansible/<name>-vault-pass`, 0600) and an encrypted vault
      with what the chosen parts need; asks for nothing it can generate.
- [x] Runs `site.yml` as root, then as `ops` (closes root's login).
- [x] Prints panel links and logins (from `/root/.homelab/`), the first user's VLESS link and
      WireGuard QR code, and where they are stored.
- [x] Safe to run again: fills in what is missing, never overwrites an inventory or a secret.
- [x] `inventories/*/` ignored by git except `home/` (a generated setup is local until the
      owner decides otherwise).

## Step 5: CI proves it

Batch test (two builds from zero):
- [x] `fresh`, 2026-12-01 ([run 46656582179](https://github.com/kuceravyjura/multihopvpn/actions/runs/46656582179)):
      the generator built both empty VMs in 10 min 42 s, no failures, report printed. Found: the
      entry panel changed on every run (the panel adds its own `xui-dns-allow` rule when the DNS
      server is an address); fixed (panel-made `xui-*` rules are not compared), then two runs on
      the built VMs: 0 changes. Real client over VLESS and WireGuard through both hops: passed.
- [x] `home`, 2026-12-01 ([run 46674835196](https://github.com/kuceravyjura/multihopvpn/actions/runs/46674835196)):
      the entry's panel lost its certificate setting during the build (written while the panel
      ran and restarted twice within a second), so it served HTTP while its login said HTTPS.
      Fixed: the setting is written with the panel stopped, checked, and checked again after the
      panel login is made. Reproduced by clearing it on the built lab: repaired, then 0 changes;
      real client over VLESS and WireGuard: passed.

- [x] `lab-build` input `fresh`: the generator against the reset lab VMs into a throwaway
      inventory, without the owner's vault; certificates self-signed (private addresses); then
      the second run and the real client test as today.

## Step 6: README

- [x] "Set it up yourself": requirements (two Debian 13 VPS, 512 MB / 1 GB, a Linux or WSL
      machine with Ansible), the one command, what comes out, what to switch on later (domain,
      bot, monitoring, tunnel).

**Done when** (the plan page's roadmap E): CI turns two empty VMs into a working two-hop VPN with
no manual steps and none of the owner's data.
