# State and drift, 2026-12-04 (after Server 2 was filtered from Russia)

Snapshot taken 2026-12-04 ~15:00–15:40 MSK. **Read-only**: nothing was changed on any server
to write this. Sources: a shell snapshot of each server (`wg show`, `ss`, `nft`, the generated
Xray config, Prometheus targets and alerts) and a full `site.yml --check` against every host.

This is a point-in-time record. Section 0 lists follow-up changes documented after the
snapshot. The [incident postmortem](../postmortems/2026-12-04-relay-exit-unreachable.md)
summarizes impact and recovery.

## 0. Done after this snapshot (same day, owner's decisions)

| Finding | Done | Verified |
|---|---|---|
| A | Server 3's firewall re-applied (`--tags firewall`) and disarmed at 15:52 MSK | public: tcp 80, 443, 1111, udp 51900; admin ports on wg-mgmt only; relay still exits in NL |
| B | wg-mgmt peer Server 1 ↔ Server 2 removed on both; Server 2 ↔ Server 3 added | peer lists; ping S2 → S3 over wg-mgmt |
| B | Watcher removed from Server 1, running on Server 3 (role now removes itself when off) | Server 1 has no watcher units; Server 3's runs every minute without failures |
| D | Server 3 scraped from Server 2 (node exporter); relay probe expects `NL` | Prometheus `up{host="s3-nl"} = 1` |
| — | ADR 0001 / 0005 amendments, roadmap 4.6–4.8, drill run order (disarm step) | — |

**Owner's decisions:** users on Server 2 stay as they are (their profiles are a backup line that
works from mobile networks); only the WireGuard link between the servers is cut, never the VLESS.
Server 3: no WireGuard for users; inbound 8443 stays empty, ready for a VLESS client if needed.
wg-mgmt from the PC stays; a second door through the relay is a low-priority task (roadmap 4.6).

Still open: finding C (one PR, no deploy from `main` before it), Server 1's monitoring through
the relay (roadmap 4.7).

## 1. Short version (as found, before the fixes above)

The relay works again, through the new Server 3 (Netherlands). Users of Server 1 reach Telegram,
YouTube and the rest through it, or directly through zapret if Server 3 is down.
Everything around the relay is half-moved:

| # | Finding | Risk | Fix needs |
|---|---|---|---|
| A | **Server 3's firewall is off since 13:50 MSK** (dead-man switch fired: the drill never disarmed it) | panel, AdGuard admin, node exporter and SSH are open to the internet (still behind secret path + logins) | owner's OK, ~2 min |
| B | **WireGuard still knocks between Server 1 and Server 2** in both directions (Server 1's watcher, Server 2's Prometheus) | the pattern we suspect caused the block keeps hitting Server 1's address | owner's OK, ~5 min |
| C | **`main` is older than live Server 1.** A deploy from `main` would point the relay back at the dead Server 2 | users lose Telegram/YouTube | rule: no merge/deploy until the new PR |
| D | Server 1 is invisible to monitoring; Server 3 is not monitored at all; the bot can't manage Server 1 | blind spot, no alerts | design work (section 6) |

## 2. Timeline

| When (MSK) | What |
|---|---|
| before 2026-11-22 | Server 1 ↔ Server 2: **only the VLESS relay**. WireGuard only from users to either server. |
| 2026-11-22 | This project starts: wg-mgmt overlay (ADR 0001) adds a **direct WireGuard peer Server 1 ↔ Server 2**; Prometheus on Server 2 scrapes Server 1 over it every 30 s, 9 blackbox probes cross the border, Server 1's watcher checks Server 2 every minute (ADR 0005). |
| 2026-11-22 → 12-03 | Over Server 2's uptime: **~830 MiB in / ~240 MiB out** of WireGuard with Server 1. Plus direct user WireGuard from Russia to Server 2 (one inbound: ~6 GB on 12-03). |
| 2026-12-03 ~18:15 | New TCP from Server 1 to Server 2's address is dropped (ICMP passes). The relay lives on 2 already-open connections. |
| 2026-12-03 22:36 | Last WireGuard handshake Server 1 ↔ Server 2; alerts HostDown / ReachAgentDown / TrafficExporterDown for Server 1 start (still firing). |
| 2026-12-04 night | Server 1 rebooted; relay dead. |
| 2026-12-04 ~13:00 | Server 3 built from code (restore drill: `docs/tests/2026-12-04-s3-exit-drill.md`). |
| 2026-12-04 13:29 | Last firewall change on Server 3 (SSH closed publicly); **not disarmed**. |
| 2026-12-04 13:50 | Server 3's dead-man switch unloads its firewall. |
| 2026-12-04 14:35 | Server 1's relay switched to Server 3 through a balancer with fallback to direct (zapret). |

**Owner's hypothesis:** the new cross-border management traffic (WireGuard + regular probes) got
Server 2's address marked; before the project there was none and it worked. Not provable, but it
is the one change made just before the block. The other suspect is the direct user WireGuard from
Russia to Server 2. Both lead to the same rule: **between Russia and abroad, only the VLESS relay.**

## 3. Live state per server

### Server 1 (Moscow, entry) — up 12.5 h, 242/502 MB used, swap 31 MB

- Xray (started 14:35): relay outbound to Server 3, balancer `leastPing` + `fallbackTag: direct`,
  observatory every 1 min. 2 TCP connections to Server 3, **0 to Server 2**.
- Public: tcp 80, 8443, 11139; udp: user WireGuard inbounds, the bot's range 20000–29999,
  **wg-mgmt 51900**.
- wg-mgmt peers: PC (WSL and Windows) alive; **Server 2: handshake never since boot, but
  ~0.8 MB sent / ~1.2 MB received of handshake attempts**; staging (off).
- Still running but useless now: `homelab-watcher` (checks Server 2's Prometheus over wg-mgmt:
  715 failures, already alerted to ntfy), blackbox exporter (its relay probe expects
  `loc=LT`, the relay now exits in NL).
- Firewall extra rule: Server 2's address may reach the panel port (old "second way in").
- zapret active; UDP desync is limited to port 443 and 50000–65535 **with host lists**
  (Discord list for the high range), so wg-mgmt (51900) is probably not touched. *Not verified.*

### Server 2 (Lithuania, monitoring + bot) — up 12.5 days, 521/961 MB, **swap 238 MB used**

- Prometheus targets: Server 2 all up; **Server 1 node / reach / xui / relay probe all down**
  (timeout over wg-mgmt). Firing since 12-03 22:36: HostDown, ReachAgentDown,
  TrafficExporterDown (Server 1).
- The 9 cross-border probes are paused (branch `probe-interval`, applied).
- wg-mgmt peers: PC alive; Server 1 dead (last handshake 13.5 h ago); **no Server 3 peer yet**.
- Relay inbound 1111 still open (old relay client + 3 stale clients, on hold by the owner).
- Nobody watches Server 2's monitoring now (the watcher on Server 1 can't reach it).

### Server 3 (Netherlands, hidden exit) — up 3 h, 427/967 MB, swap 0

- Xray: inbound 1111 (relay, 1 client = Server 1), inbound 8443 (0 clients), WARP outbound.
- 2 TCP connections from Server 1 (the relay); the rest is user traffic leaving through it.
- **Firewall: no nftables table at all** (journal: "firewall UNLOCKED: dead-man switch was not
  disarmed", 10:50 UTC). Listening on all interfaces: 22, 80, 443, 1111, 2096, 3000, 53, 853,
  6903, 8443, 9100, 3452, 5355 (LLMNR).
  - AdGuard only answers allowed clients (private ranges + listed), so it is not an open resolver.
- wg-mgmt peers: PC alive; Server 2 listed but never connected (Server 2 doesn't have this peer yet).
- Not scraped by Prometheus; panel / AdGuard logins exist only in `/root/.homelab/*.json` here.

### Lab and CI

- `vm-entry`, `vm-exit` running (1 h); `vm-staging` off.
- CI deploy runs on every push to `main` touching `ansible/**`, after the owner approves the
  `production` environment; self-hosted runner.

## 4. Drift: code vs live

`site.yml --check` against all hosts, working tree of branch `probe-interval` (uncommitted
changes included):

| Host | Would change | Why |
|---|---|---|
| Server 1 | wg-mgmt config | drop the Server 2 peer (`wg_mgmt_skip_peers`), written but not applied |
| Server 2 | wg-mgmt config | drop the Server 1 peer, add Server 3 |
| Server 3 | firewall: arm + load rules + load at boot | the dead-man switch removed the rules |
| all | backup: systemd reload | check-mode noise (shows every run) |

Everything else, **including Server 1's Xray / balancer and Server 2's Prometheus config, matches
the working tree.** (vm-ctl failed on sudo password and vm-exit on a check-mode-only path: both
lab/check-mode noise, not drift.)

**`main` vs live is worse:** `main` has neither Server 3 nor the balancer nor the skip list. Live
Server 1 follows the working tree. So `main` must not be deployed until one PR brings it up to the
working tree (finding C).

## 5. Drift: plan (ADRs, roadmap) vs reality

| Plan | Says | Reality now | Reason |
|---|---|---|---|
| ADR 0001 management overlay | every host peers with every host over wg-mgmt; "Server 1 → Server 2 verified" | that peer is dead and should be removed; Server 1 stays reachable only from the PC | the peer is cross-border WireGuard (finding B) |
| ADR 0005 monitoring placement | probes in both directions; watcher on Server 1; Server 2 scrapes Server 1 | probes paused; watcher useless; Server 1 not scraped | all three cross the border |
| ADR 0007 reachability | Server 1 "user" path checked via the panel's own routing | the agent runs, but its metrics can't reach Prometheus | same |
| ADR 0010 users from Telegram | the bot manages users on both servers | bot can't reach Server 1's panel API | same |
| ADR 0013 / 0014 one entry + one exit | the exit is Server 2 | the exit is Server 3, with a balancer and fallback to direct | Server 2 filtered |
| Roadmap 2 | 1.x prove base; 2.2 subscriptions; 3.x fleet | not started today; incident work first | incident |
| Roadmap 1.3 restore drill | late December | partly done today on Server 3 (without the database) | new server arrived |

## 6. What to do, in order (each needs the owner's OK)

### Priority 1: prevent a new block

1. **Server 3 firewall back on** (finding A): `site.yml --tags firewall -l s3-nl`, then
   `ssh vps3 sudo homelab-fw-disarm` within 20 min. Undo: the dead-man switch itself, or
   `nft delete table inet homelab`.
2. **Stop the WireGuard knocking** (finding B): `--tags wg_mgmt -l s1-msk,s2-lt` (drops the
   S1↔S2 peer, adds S2↔S3); stop and disable `homelab-watcher.timer` on Server 1. Undo: remove the
   two `wg_mgmt_skip_peers` lines and re-run; re-enable the timer.
3. **Keep Server 3 hidden:** no user profiles there, no probes to it from Russia; close inbound
   8443 in the panel or leave it with 0 clients behind the firewall.
4. **Move users in Russia off direct Server 2 profiles** (by hand in Server 1's panel for now).
5. **Remove Server 1's firewall rule for Server 2's address** (old "second way in").
6. **Decide on the PC → Server 1 wg-mgmt:** it is WireGuard from abroad to a Moscow address,
   the same pattern. Options: keep (main way in), or later SSH/panel through the relay.

### Priority 2: get the homelab working again (lab/staging first)

1. **One PR** from `main` with all of today's work (Server 3, balancer, skip list, fresh-server
   fixes, drill report, this file). `ansible/roles/xui/defaults/main.yml` stays out: it is a
   leftover; restore it with `git checkout -- ansible/roles/xui/defaults/main.yml`. Merge #35
   together with it or after it, never alone.
2. **Monitoring inside the relay** (research then lab): Xray reverse proxy so that Server 2
   reaches Server 1's exporters and panel API through Server 3
   (Server 2 —wg→ Server 3 —inside the relay→ Server 1). Server 1 only ever opens outgoing
   connections. Check which reverse form the panel's Xray supports before building.
3. **Monitor Server 3** from Server 2 over wg-mgmt (both abroad).
4. **New watchers:** Server 3 watches Server 2's monitoring and Server 2 watches Server 3.
5. **Fix the relay probe:** expect the exit's country from the inventory, not a fixed `LT`.
6. **Update ADR 0001 and 0005** and roadmap "where the plan changed" with the rule:
   *no cross-border traffic except the relay.*
7. **Drill run order:** add "disarm the firewall" after every firewall change (finding A).

### Small items

- Copy Server 3's panel and AdGuard logins from `/root/.homelab/` to Bitwarden.
- Stop the lab VMs when not used.
- Server 2 uses 238 MB of swap: watch it before adding work there.

## 7. Open questions

- Was it the management traffic, the direct user WireGuard, or both? Unknown; avoid both.
- Does zapret touch wg-mgmt packets on Server 1? Probably not (host lists), not verified.
- Should Server 2 ask its hoster for a new address later, or stay for users abroad only?
