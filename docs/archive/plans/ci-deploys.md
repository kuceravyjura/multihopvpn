# Plan: CI deploys from a home runner (roadmap F, ADR 0012)

**Status: done 2026-12-01** with option **A (a separate WSL distro)**, including the from-zero
lab build. Options and their trade-offs: [ci-runner-options.md](../../research/ci-runner-options.md).
Operation: [runbook 16](../../runbooks/16-ci-runner.md).

Steps marked **owner** need a person: administrator rights, GitHub settings, or typing a token or
the vault password. Everything else is scripted.

## The result

```
pull request (branch in this repo)
  ├─ lint ............................ GitHub's machines (forks too)
  └─ plan ............................ homelab-ci (when on): ansible --check on Server 2 and
                                        Server 1, summary posted on the pull request
merge to main
  └─ deploy .......................... waits for the owner's approval (environment "production")
        ├─ Server 2: apply, then health check (probes, bot, panel --check clean)
        └─ Server 1: same; stops at the first failure
manual
  └─ lab-build ....................... homelab-ci: two empty VMs → working chain → second run
                                        → real client through both hops (runbook 15)
```

On: `wsl -d homelab-ci -- true` (or `scripts/Start-Ci.ps1`). Off: `scripts/Stop-Ci.ps1`, which
refuses while a job runs. Nothing is used while off; ~1.2 GB while on, mostly WSL's own base and
file cache. While the runner is off, a pull request's "plan" check waits (GitHub keeps it queued
up to 24 h).

## Files

| Path | What |
|---|---|
| `scripts/New-CiWsl.ps1` | creates the distro (no admin) and starts the bootstrap |
| `scripts/ci-bootstrap.sh` | inside the distro: installs git and Ansible, clones the repo, runs `ci.yml` |
| `ansible/ci.yml`, `ansible/roles/gha_runner/` | the runner itself: pinned release + checksum, systemd service |
| `scripts/Start-Ci.ps1`, `Stop-Ci.ps1` | switch CI on and off |
| `scripts/ci-ansible.sh`, `ci-summary.py`, `ci-health.py` | one playbook run (output to a local log only), the public summary, health checks between servers |
| `.github/workflows/plan.yml`, `deploy.yml`, `lab-build.yml` | the jobs |

## Decisions

| Question | Decision |
|---|---|
| Where the runner lives | A: a separate WSL distro, `homelab-ci`, Debian 13 |
| How it reaches the servers | through the PC's own Windows tunnel; no tunnel peer of its own |
| What deploys | every role except `firewall`, `hardening` and `wg_mgmt` (lock-out risk; those stay manual) |
| Who approves production | the owner, in GitHub (environment `production`, required reviewer, no admin bypass) |
| Lab build | manual workflow; the owner resets the VM checkpoints first |

## Stage 1: the machine (done 2026-11-30)

- `New-CiWsl.ps1` installs Debian 13 as `homelab-ci`, user `gha` without sudo.
- `/etc/wsl.conf`: systemd on, no Windows drives (`[automount] enabled=false`), no Windows
  programs or PATH (`[interop] enabled=false`, `appendWindowsPath=false`).
- Checked: `/mnt/c` and `/mnt/h` empty, `cmd.exe` not found, lab VMs reachable; on in 2.3 s; off →
  WSL's process gone, 0 MB; on and idle → ~1.2 GB (WSL's base incl. WSLg ~550 MB, cache ~370 MB,
  the distro ~60 MB).
- Undo: `wsl --unregister homelab-ci`.

## Stage 2: the runner configures itself (done 2026-11-30)

- `ci-bootstrap.sh` (as root): git, pipx, Ansible for `gha`, a clone of this repository and its
  collections, `gha`'s own SSH key, the servers' host keys.
- **Owner:** copies the vault password in once (`/home/gha/.ansible/homelab-vault-pass`, 0600); it
  never passes through chat or git.
- The runner's public key added to `admin_ssh_public_keys` on both servers (`--check --diff`
  reviewed first; one line each, no restart).
- Check: SSH as `ops` from the runner to both servers, and `site.yml -l s2-lt --check` runs clean.
- Found and fixed on the way:
  - **Uploads stalled above ~300 KB** from WSL through the Windows tunnel (Ansible tasks froze):
    segmentation offload is now switched off at every start by a unit from `ci-bootstrap.sh`.
  - **Line endings:** the PC's Windows checkout had deployed `.py` and rules files with CRLF, so
    the runner (a Linux checkout) saw differences. `.gitattributes` extended, both servers
    redeployed (monitoring, exporter, reach, bot; Xray untouched). Since then PC and runner agree;
    `site.yml -l s2-lt --check` takes 169 s.

## Stage 3: registration and GitHub settings (done 2026-12-01)

- Role `gha_runner` installs runner 2.338.2 (pinned), dormant until registered.
- **Owner:** registers it with a one-time token (labels `homelab`, `homelab-lan`); turns on
  "Require approval for all outside collaborators"; creates environment `production` with
  themself as required reviewer, administrators cannot bypass.
- Check: the runner shows "Idle" while on and goes "Offline" about a minute after it is switched
  off.

## Stage 4: the workflows (done 2026-12-01, pull request #1)

- `plan.yml` runs on `[self-hosted, homelab]` **only if**
  `github.event.pull_request.head.repo.full_name == github.repository`, so a fork's code never
  reaches the runner.
- `deploy.yml`: `environment: production`, `concurrency: deploy`; Server 2 → health check →
  Server 1 → health check.
- `lab-build.yml`: full build of the reset lab VMs, second run, client test (runbook 15).
- Proof: pull request #1's own plan showed no changes on both servers; merged, approved and
  deployed twice (the merge and a manual run): 0 changes, health 9/9 probes at every step, Xray
  untouched. The public job log was checked: no addresses, domains, tokens or Ansible output.
- First green `lab-build` the same day: build 14 min 42 s, second run changed only SSH hardening,
  client 200/200 over VLESS and WireGuard.

## Risks and answers

| Risk | Answer |
|---|---|
| A fork's pull request runs code on the runner | Job condition (branch must be in this repo) + approval for outside collaborators |
| A job reads the desktop's files | No Windows drives or interop; its own home, user and keys |
| Runner compromised | Root-equivalent: remove the runner and its SSH key, rotate the vault password, unregister the distro |
| A bad merge breaks a server | Approval step; Server 2 first with a health check; lock-out-prone roles stay manual |
| CI off when a pull request comes in | The check waits; switch CI on and it runs (or re-run it later) |
| A runner update breaks something | Pinned release; updated like 3x-ui: in code, tested, then rolled out |

## What stays the same

- Everything can still run by hand from the PC's everyday WSL.
- Firewall and SSH-hardening changes: by hand, with the dead-man switch.
- The recovery kit, Grafana and the PC's own tunnel are not touched.
