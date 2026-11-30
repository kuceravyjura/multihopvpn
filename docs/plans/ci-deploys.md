# Plan: CI deploys from a home runner (roadmap F, ADR 0012)

**Status:** done 2026-12-01 with option **A (WSL distro)**, except the lab build from CI (runbook 16, "Not yet"). All options and their
pros and cons: `docs/ci-runner-options.md`. Only stage 1 differs between options; stages 2–4 are
the same code. "You" = a
step only the owner can do (admin PowerShell, GitHub settings, typing a token or the vault password).

## The result

```
pull request (branch in this repo)
  ├─ lint ............................ GitHub's machines (as today; forks too)
  └─ plan ............................ homelab-ci (when on): ansible --check --diff on Server 2 and
                                        Server 1, summary posted on the pull request
merge to main
  └─ deploy .......................... waits for your approval (environment "production")
        ├─ Server 2: apply, then health check (probes, bot, panel --check clean)
        └─ Server 1: same; stops at the first failure
manual
  └─ lab build ....................... homelab-ci: runbook 15 from clean-install + client test
```

On / off:

| | A. WSL | B. VM |
|---|---|---|
| CI on | `wsl -d homelab-ci -- true` | `Start-VM homelab-ci` (admin) |
| CI off | `wsl --terminate homelab-ci` | `Stop-VM homelab-ci` (admin) |
| Cost while off | nothing | nothing |
| Cost while on | ~1.2 GB (measured; mostly WSL's own base and cache) | 1.5 GB fixed (or dynamic 768 MB–1.5 GB) |

While the runner is off, a pull request's "plan" check waits; it runs when CI comes on (GitHub
keeps it queued up to 24 h, then marks it failed; re-run any time).

## Files in the repository (both options)

| Path | What |
|---|---|
| `ansible/host_vars/homelab-ci.yml` | `ci_platform` (`wsl` / `hyperv` / `linux`), `ci_reaches_lab`; B–E: tunnel address 10.99.0.3 |
| `ansible/ci.yml` | the runner's own playbook, run inside it with a local connection |
| `ansible/roles/ci_host/` | platform details: WSL isolation (`wsl.conf`) / Hyper-V VM firewall and address / generic Linux host |
| `ansible/roles/gha_runner/` | GitHub Actions runner, pinned release + checksum, systemd service |
| `scripts/New-CiWsl.ps1` | option A: creates the distro (no admin) and starts the bootstrap |
| `homelab-vms/New-LabVm.ps1` | option B: already exists (`-Name homelab-ci -MemoryMB 1536 -CpuCount 2 -DiskGB 20`) |
| `scripts/ci-bootstrap.sh` | inside either: installs git and Ansible, clones the repo, runs `ci.yml` |
| `.github/workflows/plan.yml`, `deploy.yml`, `lab-build.yml` | the jobs |
| `docs/runbooks/16-ci-runner.md` | build, switch on/off, change option, remove, if compromised |

## Stage 0: decisions to confirm

| Question | Proposal |
|---|---|
| Option | **A (WSL)**; B built once to prove it; C/D/E written (`linux` path), not tested |
| Distro / OS | Debian 13 for both (same as the lab and future servers) |
| Addresses | A: the PC's own tunnel (none of its own); B–E: wg-mgmt 10.99.0.3; B on the LAN: 192.168.0.73 |
| What deploys | every role except `firewall` and `hardening` (those stay manual) |
| Who approves production | you, in GitHub (environment `production`, required reviewer) |
| Lab build | manual workflow; you reset the checkpoints first |

## Stage 1: the machine (differs per option)

**A. WSL (me, no admin):**
- `scripts/New-CiWsl.ps1`: installs Debian 13 as a distro named `homelab-ci`, user `gha`.
- `/etc/wsl.conf`: systemd on; `[automount] enabled=false`; `[interop] enabled=false`,
  `appendWindowsPath=false`. Check: `/mnt/c` and `/mnt/h` are empty, `cmd.exe` is not found.
- Verify: it reaches the lab VMs; it starts and stops cleanly; memory is freed when off.
- **Done 2026-11-30:** Debian 13, systemd, user `gha` without sudo; no Windows drives mounted, no
  Windows programs or PATH; lab VMs reachable; on in 2.3 s; off → WSL's process gone, 0 MB; on and
  idle → ~1.2 GB (WSL's base incl. WSLg ~550 MB, cache ~370 MB, the distro ~60 MB).
- **Undo:** `wsl --unregister homelab-ci`.

**B. VM (you, ~15 min, as runbook 15 §1):**
- Administrator PowerShell: `.\homelab-vms\New-LabVm.ps1 -Name homelab-ci -MemoryMB 1536 -CpuCount 2 -DiskGB 20 -IsoPath <Debian 13 ISO>`.
- Install Debian 13 (SSH server + standard utilities), then `lab-vm-init.sh homelab-ci 192.168.0.73 <user>`.
- **Undo:** `Remove-VM homelab-ci` and its folder.

## Stage 2: the runner configures itself (same for both)

- `scripts/ci-bootstrap.sh` inside the machine (as root): git, pipx, Ansible for `gha`, a clone of
  this repository and its collections, `gha`'s own SSH key, the servers' host keys.
- **You:** copy the vault password in once (`/home/gha/.ansible/homelab-vault-pass`, 0600); it never
  passes through chat or git.
- From the PC (me): the runner's public SSH key into `admin_ssh_public_keys` (`hardening`), with
  `--check --diff` first and only with your OK.
- A only: **no tunnel peer.** WSL's traffic leaves through Windows, so the runner uses the PC's own
  WireGuard tunnel; an interface of its own would clash (one shared network stack). B–E get their
  own peer (`wg_mgmt`) at this point.
- **Check:** from inside the runner, SSH as `ops` to both servers and
  `ansible-playbook site.yml -l s2-lt --check` runs clean.
- **Undo:** remove the key from the vars and re-run `hardening` on the servers (B–E: also the peer,
  `wg_mgmt`).
- **Done 2026-11-30 (A):** bootstrap run; vault password copied in (from the everyday distro, typed
  in its own shell: `wsl.exe` re-splits arguments with spaces, and the CI distro cannot start in a
  Windows folder, so `--cd ~`); the key added on both servers (one line each, no restart); SSH from
  the runner to both servers works.
- **Found and fixed on the way (2026-11-30/12-01):** uploads from WSL through the Windows tunnel
  stalled above ~300 KB (Ansible tasks froze): segmentation offload off, set at every start by a
  unit from `ci-bootstrap.sh`. And the PC's Windows checkout had turned the deployed `.py`/rules
  files into CRLF, so the servers held CRLF copies and the runner (a Linux checkout) disagreed:
  `.gitattributes` extended, the PC's files refreshed, both servers redeployed (monitoring,
  exporter, reach, bot; Xray untouched). Since then the runner's `site.yml -l s2-lt --check` takes
  169 s and PC and runner see the same.

## Stage 3: the runner itself (same for both; me + you)

- Role `gha_runner` (via `ci.yml`): pinned runner release, systemd service for `gha`, labels
  `self-hosted, homelab`; starts with the distro or VM.
- **You:** GitHub → repo → Settings → Actions → Runners → "New self-hosted runner" → copy the
  one-time registration token and run the one command I prepare (expires within the hour).
- **You:** Settings → Actions → General → "Require approval for all outside collaborators".
- **You:** Settings → Environments → new `production` → required reviewer: you.
- **Check:** the runner shows "Idle" while on, "Offline" when off.
- **Undo:** remove the runner in GitHub.
- **Done 2026-12-01 (A):** runner 2.338.2 installed by `ci.yml` (role `gha_runner`, dormant until
  registered); registered as `homelab-ci` with labels `homelab, homelab-lan`; online ("Listening for
  Jobs") when the distro runs, offline about a minute after `wsl --terminate homelab-ci`. Fork
  pull requests: approval required for all external contributors. Environment `production`:
  you as required reviewer, administrators cannot bypass.

## Stage 4: the workflows (same for both; reviewed in a pull request)

- `lint.yml` unchanged (GitHub's machines).
- `plan.yml` (on `pull_request`): runs on `[self-hosted, homelab]` **only if**
  `github.event.pull_request.head.repo.full_name == github.repository`; `--check --diff` on
  Server 2 and Server 1 (`no_log` already hides tokens and keys), a short summary on the PR.
- `deploy.yml` (on push to `main`, and manual): `environment: production`, `concurrency: deploy`;
  Server 2 → health check → Server 1 → health check; skips `firewall,hardening`.
- `lab-build.yml` (manual only): full build of `lab` from root, second run must change only root
  login, client test with the test-user configs (runbook 15 §3).
- **Check:** a harmless pull request shows "no changes" for both servers; after merge and your
  approval, the deploy runs and changes nothing.
- **Undo:** delete the workflow files (deploys go back to the PC; nothing depends on CI).
- **Done 2026-12-01:** `plan.yml` and `deploy.yml` (with `scripts/ci-summary.py`, `ci-health.py`),
  via pull request #1: its own plan showed no changes on both servers; merged, approved, deployed
  (twice: the merge and a manual run): 0 changes, health 9/9 probes at every step, Xray untouched.
  The public job log was checked: no addresses, domains, tokens or Ansible output. On the way:
  `Start-Ci.ps1` / `Stop-Ci.ps1` (the distro must be kept running; the runner must sign off),
  the service via `runsvc.sh`, the runner's `.path`, and `known_hosts` that had lost its keys.
  `lab-build.yml` is not done yet (runbook 16).

## Proving option B too

Option A is the one in use. B is kept working the cheap way: once, after stage 3, build B as well,
check that its runner registers and a manual `plan` run passes on it, then remove it again
(`Stop-VM`, unregister the runner). Runbook 16 records the date of that check, like runbook 15
records its builds.

## What stays the same

- Everything can still run by hand from the PC's existing WSL, exactly as today.
- Firewall and SSH-hardening changes: by hand, with the dead-man switch.
- The recovery kit, Grafana and the PC's own tunnel are not touched.

## Risks and answers

| Risk | Answer |
|---|---|
| A fork's pull request runs code on the runner | Job condition (branch must be in this repo) + "approval for outside collaborators" |
| A job reads the desktop's files | A: no Windows drives or interop, own home and keys; B: separate machine |
| Runner compromised | Root-equivalent: remove runner, SSH key, tunnel peer; rotate the vault password; delete the distro / VM |
| A bad merge breaks a server | Approval step; Server 2 first with a health check; dead-man-protected roles stay manual |
| CI off when a PR comes in | The check waits; switch CI on and it runs (or re-run later) |
| Runner software update breaks | Pinned release; updated like 3x-ui: in code, tested, then rolled out |

## Effort

Stage 1: A ~1 short session (me), or B ~15 min (you). Stage 2: ~1 session (one production change,
with your OK). Stage 3: you, ~5 min of clicks plus one command. Stage 4: ~1 session, reviewed as a
pull request. Proving B: ~1 extra session, once.
