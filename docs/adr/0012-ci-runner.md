# ADR 0012: CI deploys from a self-hosted runner in a separate WSL distro

**Status:** accepted 2026-11-30 (option A); in use since 2026-12-01 (runbook 16), including
the from-zero lab build.

## Context

Every check and deploy runs by hand from the home PC (WSL). GitHub Actions only lints. Roadmap F
wants: a pull request shows what would change on the servers (`--check --diff`), a merge applies
it, and CI can prove the build from zero (runbook 15).

Constraints:

- **Reach.** The servers accept SSH only over the management tunnel (wg-mgmt, 10.99.0.0/24). The
  lab VMs are on the home LAN. A runner must be inside both.
- **Secrets.** A deploy needs the vault password and an SSH key that becomes root on the servers
  (`ops` has passwordless sudo). Whatever holds them is as sensitive as the servers themselves.
- **The repository is public.** On a public repo a pull request from a fork can run workflow code;
  on a self-hosted runner that code would run next to the secrets above. GitHub's own guidance
  is not to use self-hosted runners with public repositories unless this is closed off.
- **The PC's resources stay the owner's.** CI must cost nothing while it is not wanted.

Options (pros and cons of each: [`docs/research/ci-runner-options.md`](../research/ci-runner-options.md)): A. a separate WSL distro,
B. a Hyper-V VM, C. a Linux PC (container or VM), D. a second computer at home, E. a remote VPS.
Not an option: the existing WSL distro (a job could read the desktop's keys, vault password and
all Windows drives), or Server 1 / Server 2 themselves (one breach would become two).

## Decision

**A: a separate WSL distro `homelab-ci`**, off unless switched on (`wsl -d homelab-ci -- true` /
`wsl --terminate homelab-ci`), with no Windows drives or interop. The owner wants the PC's
resources free when CI is not in use; A is the only option that costs nothing while off and needs
no extra hardware. Only A is built. The others need no different code inside the machine (the
bootstrap below is the same on any Debian 13), only a different way to create the machine and,
for B–E, a tunnel peer of their own.

Whichever option:

- **Self-configured.** A bootstrap inside the machine clones this repository and runs `ci.yml` with
  a local connection: same roles, same pinned runner release, same checks. The platform only
  decides a few details (WSL: `wsl.conf` isolation; VM: firewall and static address).
- **Holds only:** the vault password and its own SSH key (authorized for `ops`). Not the
  desktop's keys, not the recovery kit. Options on their own machine (B–E) also get their own
  tunnel peer; A reaches the servers through the PC's Windows tunnel and needs none.
- **Fork pull requests never reach it.** Every job that runs on it has a condition that the event is
  a push to `main`, a manual run, or a pull request whose branch is in this repository. Second
  lock: "Require approval for all outside collaborators". Lint stays on GitHub's machines.
- **Production needs a human click.** Environment `production` with the owner as required
  reviewer: Server 2, health check, Server 1, stopping at the first failure. One deploy at a time.
- **Not automated at first:** `firewall` and `hardening` (lock-out risk; the dead-man switch needs a
  human) stay manual from the PC; the lab build is a manual workflow that expects the VMs reset.
- **While the runner is off,** pull-request checks wait in GitHub (queued up to 24 h); nothing else
  is affected.

## Consequences

- CI runs only while switched on; pull-request checks wait until then (queued up to 24 h).
- Measured: nothing while off; ~1.2 GB while on, mostly WSL's own base (kernel, WSLg) and file
  cache rather than CI (2026-11-30). A Hyper-V VM would hold 1.5 GB while on.
- Weaker isolation than a VM (one shared kernel): files and Windows are out of reach for a job, a
  kernel exploit would not be.
- Depends on the PC's Windows tunnel being up (it is, while Windows runs); WSL distros share one
  network stack, so an own tunnel interface would clash with the everyday distro's `wg-mgmt`.
- Switching to another option later: build it, register it, remove the old runner in GitHub, run
  Ansible once on the servers for its new keys (runbook 16).
- Either way, if the runner is ever suspected compromised: remove it in GitHub, remove its SSH key
  and tunnel peer (one Ansible run), rotate the vault password, `wsl --unregister homelab-ci`.
- Later: a Windows scheduled task (admin) that resets the lab checkpoints on request, so the
  from-zero build can run unattended.

## Amendment 2026-12-03: the health check sends real traffic through the relay

Before, the deploy's health check knew the relay only as an open port (`s2-relay-1111`) and a
correct camouflage (`s2-relay-camouflage`): a relay that accepts connections but carries nothing
(a 3x-ui or Xray upgrade changing the inbound, a key mismatch) passed both, and the deploy went on
to Server 1. Now Server 1 has a second local SOCKS inbound, `127.0.0.1:10809`, that always goes
through the relay (never directly), and its blackbox exporter fetches Cloudflare's trace page
through it (probe `s1-relay-traffic`, module `relay_traffic`): it must answer and show Server 2's
country. It runs all the time, so a broken relay also raises `ProbeFailed`. Proven in the lab:
stopping the exit's panel turns the probe to 0 at once, starting it turns it back to 1, and the
users' path (10808) is unaffected. Upgrades of 3x-ui or AdGuard still pass `lab-build` (a real
client through the chain) before they merge.
