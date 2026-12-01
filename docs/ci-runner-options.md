# Where to run the CI runner: options

CI deploys (roadmap F, ADR 0012) need a **self-hosted GitHub Actions runner**: a machine that can
reach the servers over the management tunnel and holds the vault password. GitHub's own machines
cannot do that. This page compares the places it can live, so you can pick the one that suits
you. The runner sets itself up the same way everywhere (a bootstrap clones this repository and
runs `ansible/ci.yml` locally); only how the machine comes into existence differs.

**This homelab uses A** (ADR 0012).

## At a glance

| | A. WSL distro | B. Hyper-V VM | C. Linux PC | D. Second PC at home | E. Remote VPS |
|---|---|---|---|---|---|
| Reaches the servers | ✓ via the PC's tunnel | ✓ own tunnel peer | ✓ own peer | ✓ own peer | ✓ own peer |
| Reaches the lab VMs (from-zero build) | ✓ | ✓ | ✓ same LAN | ✓ same LAN | ✗ |
| Available | when switched on | while the PC is on | while it is on | always | always |
| Cost to your main PC | nothing while off; ~1.2 GB while on* | 1.5 GB while on | as A or B | none | none |
| Secrets stay at home | ✓ | ✓ | ✓ | ✓ | ✗ |
| Isolation from your files | good (shared kernel) | strong | depends (see C) | strong | strong |
| Extra cost | none | none | none | the hardware | monthly bill |
| Status here | **in use** | not built | not built | not built | not built |

\* WSL's own base (kernel, WSLg) plus cache, paid by whichever WSL distro runs first; see A.

## A. Separate WSL distro on the Windows PC (`homelab-ci`)

Created by `scripts/New-CiWsl.ps1` (no admin). On: `wsl -d homelab-ci -- true`. Off:
`wsl --terminate homelab-ci`.

**Pros**
- Costs nothing while off (measured: WSL's process gone within a minute), on again in ~2 s.
- While on: ~1.2 GB (measured 2026-11-30). Mostly WSL itself, not CI: ~550 MB WSL's own base
  (kernel and WSLg, its Linux-GUI support), ~370 MB file cache Windows can take back, ~60 MB the
  distro's processes. If your everyday WSL distro is already running, that base is already paid
  and CI adds little.
- No admin rights, no installer, created and removed in a minute.
- Cut off from your desktop: no Windows drives (`/mnt/c`, `/mnt/h`), no Windows programs, its own
  user and keys.

**Cons**
- CI works only while you have it switched on; pull-request checks wait until then (up to 24 h).
- All WSL distros share one kernel: files are out of reach for a job, a kernel exploit would not be.
- Needs the PC's own WireGuard tunnel (`homelab-mgmt` in Windows) to be up: WSL's traffic leaves
  through Windows, so the runner reaches the servers through it and needs no tunnel peer of its
  own (tested 2026-11-30 with the everyday WSL distro stopped). A second WireGuard interface
  inside WSL would clash anyway: all WSL distros share one network stack.

**Pick it if** you want CI on demand and your PC's resources free the rest of the time.

## B. Hyper-V VM on the Windows PC

Unlike A, a VM on the LAN does not go through Windows' tunnel: it gets its own tunnel peer
(address and key, one Ansible run on the servers).

Created by `homelab-vms/New-LabVm.ps1 -Name homelab-ci -MemoryMB 1536 -CpuCount 2 -DiskGB 20`
(admin), Debian 13 as in runbook 15.

**Pros**
- Its own kernel and disk: the strongest boundary you can have on the same PC.
- Can simply stay on whenever the PC is on, so pull-request checks run straight away.
- Same tooling as the lab VMs (checkpoints, reset, LAN address).

**Cons**
- Holds its memory while running (1.5 GB, or dynamic 768 MB–1.5 GB).
- Needs admin to create, start and stop; one more machine to install.

**Pick it if** you want CI available whenever the PC is on, or the stronger boundary matters
more to you than the memory.

## C. A Linux PC (if your main computer runs Linux)

Any Debian 13 / Ubuntu machine works, **but not directly in your desktop session**: a job there
could read your files, the same problem as running it in your everyday WSL. Give it its own space:
a container (Incus/LXD, systemd-nspawn: the Linux counterpart of A) or a KVM/libvirt VM (the
counterpart of B).

**Pros**
- No Windows or WSL layer; containers on Linux are light and start in a second.
- Same on/off choice as A (container) or always-on as B (VM).

**Cons**
- You set up the container or VM yourself; the repository only covers what happens inside it.
- Isolation is only as good as that container or VM.

**Pick it if** your main machine is Linux.

## D. A second computer at home (old laptop, mini PC, Raspberry Pi 4/5)

Install Debian 13 (Raspberry Pi: 64-bit; GitHub provides an arm64 runner), give it an address on
the LAN, run the bootstrap.

**Pros**
- Always on, independent of your main PC: checks and deploys run any time you are at home or not.
- Costs your main PC nothing; it is its own machine (strong isolation).
- Sees the lab VMs on the LAN, so it can run the from-zero build too.

**Cons**
- Hardware to buy or find, power (a few watts for a Pi or mini PC), one more box to keep updated.
- If it is stolen or breached, it holds root-equivalent access: keep it out of reach and with
  full-disk encryption if you can.

**Pick it if** you have spare hardware and want CI that is always there.

## E. A remote VPS or cloud VM

A small separate server (any provider), Debian 13, joined to the management tunnel.

**Pros**
- Always on, works with your PC off and from anywhere.
- Nothing to run at home.

**Cons**
- Root-equivalent secrets (vault password, SSH key to the servers) on someone else's hardware.
- A monthly bill, and one more server to harden and watch.
- Cannot reach the lab VMs on your LAN: no from-zero builds (plans and deploys only; the runner
  gets no `homelab-lan` label, so lab jobs never go to it).
- **Never use Server 1 or Server 2 themselves:** a runner on one of them, holding root to the
  other, would turn one breach into two.

**Pick it if** CI must work while everything at home is off, and you accept the secrets living
on a rented server.

## How the repository handles the choice

- Inside the machine everything is the same: `scripts/ci-bootstrap.sh` installs git and Ansible,
  clones this repository and runs `ansible/ci.yml` (role `gha_runner`) with a local connection.
- Only A has its own creation script (`scripts/New-CiWsl.ps1`). For B, the lab's
  `homelab-vms/New-LabVm.ps1` creates the VM; C–E are created by hand.
- B–E sit outside the PC's Windows tunnel, so each also needs a peer in the management tunnel
  (`wg_mgmt`, one Ansible run on the servers).
- A runner that cannot see the lab VMs (E) is registered without the `homelab-lan` label, so
  lab-build jobs never go to it.
- Only one runner is active at a time. To switch: build the other, register it, remove the old
  one in GitHub, run Ansible once on the servers for its new keys (runbook 16).
