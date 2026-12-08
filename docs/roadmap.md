# Roadmap 2

**Goal:** keep what was built in [roadmap 1](archive/roadmap-1.md) proven, then give users more
ways to connect and fewer configs to handle: VLESS from the bot, one subscription link per person,
and a fleet ready for the cloud.

Started 2026-12-03. Starting point: two servers built and deployed from code with CI, monitoring,
backups and a recovery kit; users and operators managed from Telegram (ADR 0010); a Remnawave
fleet proven in the lab (ADR 0014 steps 1–5).

## Portfolio release

The production subscription pilot and [fresh staging client test](tests/2026-12-08-portfolio-rebuild.md)
passed. Review the public documentation before tagging the portfolio release. After
release, production work focuses on security updates, incident response, and periodic
recovery drills. Remnawave fleet experiments continue separately in the lab.

## 1. Prove the base again

Several changes reached production after the last from-zero build (2026-12-01): fleet access with
SSH certificates, the acme.sh pin, bot operators, MTU 1280 for WireGuard users.

| | Item | Status |
|---|---|---|
| 1.1 | From-zero lab build, `home` and `fresh` | done 2026-12-04: `home` 7 min 27 s ([run 47409899334](https://github.com/kuceravyjura/multihopvpn/actions/runs/47409899334)), `fresh` 8 min 31 s ([run 47411635639](https://github.com/kuceravyjura/multihopvpn/actions/runs/47411635639)); both: second run only SSH hardening, real client through both hops; `home` also checked by hand: the reverse tunnel (roadmap 4.7) answers from a fresh build |
| 1.2 | `fleet-build.sh` from zero again | open |
| 1.3 | Restore drill from the recovery kit | completed 2026-11-22 on clean staging; repeat as maintenance ([test log](tests/2026-11-22-first-ansible-runs.md#phase-7-first-monthly-restore-drill-runbook-09)) |

## 2. Users: more ways to connect

| | Item | Status |
|---|---|---|
| 2.1 | **VLESS from the bot, phase A:** one VLESS client per person on every user VLESS inbound of the server; direct links + QR; follows the person (disable, mark, restore, delete); operators see only their own | done 2026-12-03 (ADR 0010 amendment) |
| 2.2 | **Phase B: subscription.** One link per person listing their VLESS profiles, served only inside the VLESS tunnel, behind our own front so the backend can change (3x-ui today, Remnawave later) without people re-importing ([ADR 0015](adr/0015-subscriptions.md)) | Server 1 pilot passed 2026-12-08 with a bot-issued QR in Happ. Additional client validation and backend migration remain open. |
| 2.3 | **Phase C: more protocols,** each an inbound in Ansible, tested in the lab first. Hysteria2 is a candidate (support in 3x-ui still unclear); gRPC is skipped, Xray recommends XHTTP instead. AmneziaWG (WireGuard with obfuscation; the users' app WG Tunnel supports it) waits: switching means fixing each person's device remotely, one by one | later |

Choices so far: VLESS + REALITY with Vision over TCP, and VLESS + REALITY over XHTTP (Xray's two
recommended setups). Vision only for new clients: switching existing ones would break their
devices until re-imported. WireGuard stays the default for users who find VLESS apps hard.

## 3. Fleet (ADR 0014)

| | Item | Status |
|---|---|---|
| 3.1 | Open lab checks: nodes keep serving with the panel down; the balancer keeps a session on one exit; the subscription page lists only the person's own entries | open |
| 3.2 | Backups and a restore drill for the control node's PostgreSQL | open |
| 3.3 | Upgrade path for the pinned Remnawave images, lab first | open |
| 3.4 | Step 6: a cloud module (Terraform), written and validated in CI, never applied without a separate decision | open |

## 4. Operations and repository

| | Item | Status |
|---|---|---|
| 4.1 | Required checks (`lint`, `secrets`) on `main`'s ruleset | enforced |
| 4.2 | Bot role tests in the lint workflow; cache Ansible collections | implemented |
| 4.3 | Server 2's certificates from certbot to the `certs` role | open |
| 4.4 | Clean-ups after the 2026-11-22 incident (old databases, copies, acme.sh entries) | after 2026-12-06 |
| 4.5 | Three stale relay clients on an old camouflage name | on hold |
| 4.6 | **Second door to Server 1:** admin access (SSH, panel) through the relay as well, so a filtered wg-mgmt path from the PC does not lock the owner out. wg-mgmt from the PC stays the first door | open, low priority |
| 4.7 | **Server 1 monitoring through the relay:** Server 2 reaches Server 1's exporters and panel API via Server 3 and the relay (VLESS reverse proxy, [research](research/monitoring-through-relay.md)); lab first. Brings back Server 1's metrics, alerts and the bot's user management there | done 2026-12-04 (`xui_reverse_exit`) |
| 4.8 | CI plan/deploy name their hosts: add Server 3 (exits first), its off-server backup, traffic exporter and inventory page | done 2026-12-04 |

## 5. Extras (not planned yet)

A page for users' own traffic; central logs (Loki); single sign-on; VM images with Packer.
Written up, not built: [mobile whitelist blocks](research/whitelist-bypass-options.md).

## Where the plan changed, and why

Recorded here as it happens, as in [roadmap 1](archive/roadmap-1.md#where-the-plan-changed-and-why).

- **Lab VMs are made by PowerShell, not Terraform** (2026-12-01): the Hyper-V Terraform provider
  is unmaintained and needed WinRM, a stored password and administrator rights. Terraform stays
  for clouds only ([ADR 0014](adr/0014-fleet.md)).
- **Server 2 filtered from Russia; Server 3 is the exit** (2026-12-04): new connections from
  Server 1 to Server 2's address are dropped since 2026-12-03. A new server (Server 3, Netherlands)
  was built from code as a restore drill and became the relay's exit behind a balancer that falls
  back to direct (zapret). New rule: between Russia and abroad, only the VLESS relay (ADR 0001 and
  0005 amendments). Server 2 stays for users abroad and for the users' backup profiles. State on
  the day: [status 2026-12-04](status/2026-12-04-state-and-drift.md).
- **WireGuard users get MTU 1280** (2026-12-02): with the client's default 1420, big packets were
  dropped on narrower paths; text loaded, photos did not ([ADR 0010](adr/0010-users-from-telegram.md)).
