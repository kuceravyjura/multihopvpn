# Test log: Remnawave spike (ADR 0014 step 2)

**Date:** 2026-12-02 · **Verdict: go.** An entry node relays to exit nodes through a balancer, fails
over by itself, and keeps serving while the panel is down.

**Setup:** four lab VMs from `homelab-vms/rw-spike.psd1` (since renamed `fleet-lab.psd1`) (made by `New-LabFleet.ps1` in 144 s), Debian
13 cloud image, Docker 26.1.5 and Compose 2.26.1 from Debian's packages.

| VM | Role | Size | Software |
|---|---|---|---|
| `rw-panel` | panel | 2 vCPU, 2 GB | Remnawave backend 3.4.11, PostgreSQL 18.4, Valkey 9 |
| `rw-entry` | entry node | 1 vCPU, 1 GB | Remnawave node 3.4.6 (Xray 26.11.9) |
| `rw-exit1`, `rw-exit2` | exit nodes | 1 vCPU, 1 GB each | the same |

Everything after the VMs was done through the panel's API, no clicks: two config profiles, two
internal squads, a relay user, a test user, three nodes, one subscription host.

## The chain

- **Exit profile:** VLESS + Reality inbound `relay-in` on 8443 (camouflage `www.microsoft.com`).
- **Entry profile:** VLESS + Reality inbound `user-in` on 443; outbounds `relay-1` and `relay-2`
  (VLESS + Reality to each exit), an observatory probing them every 10 s, a `leastPing` balancer
  `exits`, and one rule: `user-in` → `exits`.
- **The entry's credential at the exits** is an ordinary Remnawave user, `spike-relay`, with a fixed
  VLESS UUID, in the squad that holds `relay-in`. The panel injected it into both exits' inbound.
- **The test user** `alice`, in the squad that holds `user-in`. Her subscription returned one
  `vless://` link to the entry with flow, Reality key and short ID filled in by the panel. An Xray
  client built only from that link was the test client.

## Results

| Test | Result |
|---|---|
| Client through the chain, both exits up | 5/5, ~0.3 s per request |
| Exit 1 powered off | 7/8 at once (one request timed out at the moment of failure), 8/8 after 15 s |
| Exit 1 back, then exit 2 powered off | 8/8, 8/8 |
| **Both exits off** | **0/4**: traffic really goes through the exits, never directly |
| Both exits cold-booted | back with no action: exits listening ~140 s after power-on (node agent ~60 s after boot, then the panel pushes the config), client 6/6 |
| **Panel down** (backend stopped, API not answering) | client 6/6: nodes keep serving with their last config |
| Panel back | 3/3 nodes reconnected, client 4/4 |

## Answers to the spike's questions

1. **Can an entry relay to exit nodes behind a balancer?** Yes. Config profiles take a full Xray
   config, so outbounds, an observatory and a balancer are allowed; the relay's credential is a
   normal user. **Go.**
2. **Memory.**
   - Panel VM: ~980 MB used of 2 GB (backend 485–640 MB, PostgreSQL 58–77 MB, Valkey 11 MB).
   - Node VM: 375–408 MB used of 1 GB; the node container 70 MB idle, 80–190 MB with Xray (Xray
     itself ~41 MB).
   - **A 512 MB entry is not realistic** with Docker and the node agent: 1 GB per node, as the docs say.
3. **Can the node agent listen on the tunnel only?** No: it listens on all addresses
   (`app.listen(NODE_PORT)`, no bind setting in node 3.4.6). Its port must be closed by the firewall
   to everything but the panel, or the tunnel.
4. **Automation.**
   - Everything used here exists in the API (config profiles, squads, users with fixed UUIDs, nodes,
     hosts, the node key from `/api/keygen`).
   - API calls need a **separate API token**. The admin's login token works only with the header
     `X-Remnawave-Client-Type: browser` (the dashboard's), and is used once to create the token.
   - The panel's HTTP API sits behind a reverse proxy normally; locally it needs
     `X-Forwarded-Proto: https` and `X-Forwarded-For`.
   - Prometheus metrics on port 3001 (basic auth).

## Notes for the roles (step 3)

- Pin images by version (`backend:3.4.11`, `node:3.4.6`); the sample compose uses `backend:3`.
- The sample `.env` holds placeholder secrets (`change_me`, `postgres:postgres`): every one must be
  generated.
- Node agent start after boot took ~60 s on the lab disks; health checks must allow for it.
- `ssh -n` in loops: without it the first `ssh` swallows the rest of a piped script.
