# Runbook 16: the CI runner (homelab-ci) and the CI workflows

**What:** a self-hosted GitHub Actions runner in its own WSL distro `homelab-ci` (ADR 0012,
option A; other options: `docs/ci-runner-options.md`). Off unless switched on. It runs:

| Workflow | When | What |
|---|---|---|
| `lint` | every push and pull request | GitHub's own machines; forks too |
| `plan` | pull requests from this repository's branches that touch `ansible/` (or the CI files) | `site.yml --check` on Server 2 and Server 1; summary posted on the pull request |
| `deploy` | a merge to `main` that touches `ansible/`, or "Run workflow" | waits for your approval (environment `production`), then health check, Server 2, health check, Server 1, health check; stops at the first failure |

All skip `firewall`, `hardening` and `wg_mgmt` (lock-out risk): those stay manual from the PC.
**This repository is public, and so are its Actions logs:** Ansible's output never goes to
GitHub. Full logs stay on the runner (`/home/gha/ci-logs/`, 30 days); GitHub gets task names and
counts (`scripts/ci-summary.py`). Health = every probe OK and no warning/critical alert firing,
asked from Prometheus on Server 2 (`scripts/ci-health.py`).

## Day to day

```powershell
.\scripts\Start-Ci.ps1    # CI on: distro up, kept up by a hidden "sleep infinity", runner online
.\scripts\Stop-Ci.ps1     # CI off: runner signs off from GitHub, distro stops, memory back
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
3. The runner's public SSH key into `admin_ssh_public_keys` (`group_vars/all/main.yml`), then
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
| "A session for this runner already exists" for a minute | the runner was killed, not stopped | wait; `Stop-Ci.ps1` signs off first |
| Ansible tasks freeze for minutes | WSL behind the Windows WireGuard tunnel: uploads over ~300 KB stall with segmentation offload on | the `homelab-offload-off` unit (bootstrap); check `ethtool -k eth0` |
| "Host key verification failed" | `known_hosts` lost its keys (a timed-out scan) | run the bootstrap again; it now stops if a key is missing |
| "ansible-galaxy: command not found" | the runner's `.path` lacks `~/.local/bin` | the role manages `.path`; restart the runner |
| The distro cannot start ("cannot find the path") | it cannot see Windows folders | add `--cd ~` to `wsl` commands |
| PC and runner disagree on the same commit | Windows line endings in deployed files | `.gitattributes` (LF for everything deployed) |

## If the runner is ever suspected compromised

It holds root-equivalent access (the vault password and an SSH key `ops` accepts):
1. GitHub → Settings → Actions → Runners → remove `homelab-ci`.
2. Remove its key from `admin_ssh_public_keys`, run `--tags hardening` on both servers.
3. Rotate the vault password (runbook 08 for the kit); `wsl --unregister homelab-ci`.

## Not yet

- **Lab build from CI** (`lab-build.yml`, runbook 15 from zero): needs the lab VMs' `clean-install`
  checkpoints to accept the runner's SSH key for root, and a way to reset them (Hyper-V admin).
- **Branch protection** for `main`: force pushes and deletions blocked (suggested); requiring pull
  requests and passing checks is a later decision.
