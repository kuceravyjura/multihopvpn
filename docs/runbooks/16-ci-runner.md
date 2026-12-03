# Runbook 16: the CI runner (homelab-ci) and the CI workflows

**What:** a self-hosted GitHub Actions runner in its own WSL distro `homelab-ci` (ADR 0012,
option A; other options: `docs/research/ci-runner-options.md`). Off unless switched on. It runs:

| Workflow | When | What |
|---|---|---|
| `lint` | every push and pull request | GitHub's own machines; forks too |
| `plan` | pull requests from this repository's branches that touch `ansible/` (or the CI files) | `site.yml --check` on Server 2 and Server 1; summary posted on the pull request |
| `deploy` | a merge to `main` that touches `ansible/`, or "Run workflow" | waits for your approval (environment `production`), then health check, Server 2, health check, Server 1, health check; stops at the first failure |

All skip `firewall`, `hardening` and `wg_mgmt` (lock-out risk): those stay manual from the PC.
**A plan (`--check`) leaves the servers as they were**, although it runs the pull request's own
panel script to compare: in check mode that script and its spec go to a private temporary folder,
removed at the end (since 2026-12-01; before, a check installed the branch's script). WARP is not
registered and the lab's test user is not made in check mode.
**This repository is public, and so are its Actions logs:** Ansible's output never goes to
GitHub. Full logs stay on the runner (`/home/gha/ci-logs/`, 30 days); GitHub gets task names and
counts (`scripts/ci-summary.py`). Health = every probe OK and no warning/critical alert firing,
asked from Prometheus on Server 2 (`scripts/ci-health.py`).

## Day to day

```powershell
.\scripts\Start-Ci.ps1    # CI on: distro up, kept up by a hidden "sleep infinity", runner online
.\scripts\Stop-Ci.ps1     # CI off: runner signs off from GitHub, distro stops, memory back
                          # refuses while a job runs or a run is queued/awaiting approval (-Force overrides)
```

- While off: a pull request's `plan` waits (GitHub keeps it queued up to 24 h); a merge's `deploy`
  waits for your approval and then for the runner. Nothing else is affected.
- Approve a deploy: Actions → the waiting `deploy` run → Review deployments → `production` →
  Approve and deploy.
- After a quick off → on, the runner may need about a minute: GitHub keeps the old session that
  long. After a longer break it is online in seconds.
- Memory: nothing while off; ~1.2 GB while on, mostly WSL's own base and cache (measured).
- Full log of a run: `wsl -d homelab-ci -u gha --cd ~ -- ls ci-logs` (names carry the run ID).

## Build it from nothing (as done 2026-11-30)

1. `.\scripts\New-CiWsl.ps1`: Debian 13 distro `homelab-ci`, user `gha` (no sudo), no Windows drives
   or interop, systemd on.
2. Bootstrap (as root, piped in; the distro cannot read Windows files):
   ```bash
   wsl -d homelab-ci -u root -- bash -s < scripts/ci-bootstrap.sh
   ```
   Installs git, Ansible (pipx), the repository and collections, `gha`'s SSH key (printed), the
   servers' host keys (stops if one is missing), the offload fix (below) and, once the vault
   password is there, the runner (`ansible/ci.yml`, role `gha_runner`, pinned release).
3. The runner's public SSH key into `admin_ssh_public_keys` (`inventories/home/group_vars/all/main.yml`), then
   `site.yml -l s2-lt,s1-msk --tags hardening` (`--check --diff` first). Only the public half is in git.
4. The vault password, typed in the everyday distro's own shell (`wsl -d Ubuntu-24.04`), never in
   chat or PowerShell:
   ```bash
   W="wsl.exe -d homelab-ci -u gha --cd ~ --"
   $W install -m 600 /dev/null .ansible/homelab-vault-pass < /dev/null
   cat ~/.ansible/homelab-vault-pass | $W tee .ansible/homelab-vault-pass > /dev/null
   ```
   Then run the bootstrap again (it installs the runner now).
5. Register: repository → Settings → Actions → Runners → New self-hosted runner (Linux x64), copy
   only the token:
   ```powershell
   wsl -d homelab-ci -u gha --cd ~ -- actions-runner/config.sh --unattended --replace --url https://github.com/kuceravyjura/multihopvpn --name homelab-ci --labels homelab,homelab-lan --token <TOKEN>
   ```
   Then `.\scripts\Start-Ci.ps1`.
6. GitHub settings: Actions → General → fork pull request workflows: require approval for all
   external contributors. Environments → `production`: you as required reviewer, administrators
   cannot bypass, deployment branches: `main` only.

## Updating

- **The runner release:** new version + checksum in `roles/gha_runner/defaults/main.yml` (GitHub's
  release API, like 3x-ui), commit, push, run the bootstrap again (it pulls and runs `ci.yml`).
- **Anything else in the runner** (offload unit, host keys): the bootstrap is safe to run again.

## When something is wrong

| Symptom | Cause found here | Fix |
|---|---|---|
| Jobs stay "queued" | the distro is not running (`wsl -d homelab-ci -- true` does not keep it up) | `Start-Ci.ps1` |
| A deploy stopped midway ("cancelled") | CI was switched off while it ran: 2026-12-01 a deploy queued behind `lab-build` was cut off on Server 2 (0 changes) | `Stop-Ci.ps1` now refuses while busy; check both servers' health, run `deploy` again |
| "A session for this runner already exists" for a minute | the runner was killed, not stopped | wait; `Stop-Ci.ps1` signs off first |
| Ansible tasks freeze for minutes | WSL behind the Windows WireGuard tunnel: uploads over ~300 KB stall with segmentation offload on | the `homelab-offload-off` unit (bootstrap); check `ethtool -k eth0` |
| "Host key verification failed" | `known_hosts` lost its keys (a timed-out scan) | run the bootstrap again; it now stops if a key is missing |
| "ansible-galaxy: command not found" | the runner's `.path` lacks `~/.local/bin` | the role manages `.path`; restart the runner |
| The distro cannot start ("cannot find the path") | it cannot see Windows folders | add `--cd ~` to `wsl` commands |
| "Timeout (12s) waiting for privilege escalation prompt" (shown as unreachable) | the runner's path to a server stalled for a few seconds (twice on 2026-12-01, Server 2); sudo itself answers in ~12 ms | `timeout = 30` and SSH `retries = 3` in `ansible.cfg`. The path to Server 2 also drops packets now and then (up to 7%, measured 2026-12-01; Server 1: 0%), so plan and deploy run each host through `scripts/ci-ansible.sh`, which tries once more when a host was only unreachable (nothing failed) |
| PC and runner disagree on the same commit | Windows line endings in deployed files | `.gitattributes` (LF for everything deployed) |

## If the runner is ever suspected compromised

It holds root-equivalent access (the vault password and an SSH key `ops` accepts):
1. GitHub → Settings → Actions → Runners → remove `homelab-ci`.
2. Remove its key from `admin_ssh_public_keys`, run `--tags hardening` on both servers.
3. Rotate the vault password (runbook 08 for the kit); `wsl --unregister homelab-ci`.

## The lab build from CI (`lab-build.yml`)

Runbook 15 from zero, with no manual steps after making the VMs: build as root, a second run as `ops`
(only SSH hardening may change), then a real client (VLESS and WireGuard) through both VMs.
Manual only; it touches the lab, never the servers.

1. The runner's key must be in `admin_ssh_public_keys` (it is): the lab VMs get root's keys from
   there through cloud-init.
2. Fresh VMs (`New-LabFleet.ps1 -Fleet .\homelab-vms\lab-pair.psd1 -Recreate`, no administrator,
   runbook 15 section 2), `Start-Ci.ps1`, then `gh workflow run lab-build --ref main` (or the
   Actions tab). The runner itself cannot make VMs: it has no Windows access (ADR 0014).
3. GitHub shows the build time, the second-run verdict and the client results; the full logs are in
   `~/ci-logs/lab-<run id>-*.log` on the runner.

First green run 2026-12-01 (run 46543945275): build 14 min 42 s (9 min from the PC; the runner
shares the PC), second run only SSH hardening, client 200/200 over both VLESS and WireGuard, the
exit's relay inbound carried the traffic. Earlier runs found: VMs still booting (now waits 3 min),
`curl` missing on the runner, WireGuard MTU too big for WSL (client test uses 1200), and the
zramswap restart failing once on the 512 MB VM under memory pressure (the handler now retries).

## Update PRs (`renovate.yml`, since 2026-12-03; replaced Dependabot)
Renovate runs daily on a GitHub-hosted runner (it needs no access to the servers) and opens PRs
for every pin listed in `renovate.json`: actions, lint tools, 3x-ui, AdGuard, the Actions runner,
acme.sh, Docker images, and Renovate's own version. The issue "Updates (Renovate)" lists what is
waiting, held back or failed; ticking a box there makes the next run act on it.

- **Identity:** a GitHub App of the owner's, installed on this repository only. GITHUB_TOKEN is
  not used: PRs made with it start no workflows, so lint and plan would not run on them.
  Variable `RENOVATE_APP_CLIENT_ID`, secret `RENOVATE_APP_PRIVATE_KEY` (repository settings).
  App permissions (repository): Contents, Pull requests, Issues, Workflows, Commit statuses,
  Checks: read and write; Administration, Dependabot alerts: read. Nothing expires; to revoke,
  delete the app's private key or uninstall the app.
- **Manual run:** Actions → renovate → Run workflow. The box "dry run" is ticked by default:
  it only logs what it would do. Untick it for a real run.
- **Nothing merges by itself.** A 3x-ui or AdGuard PR also needs `lab-build` on its branch
  (the PR text says so); merging it upgrades the servers on the next deploy (runbook 15).

## Open
- **Branch protection** for `main`: force pushes and deletions blocked (suggested); requiring pull
  requests and passing checks is a later decision.
