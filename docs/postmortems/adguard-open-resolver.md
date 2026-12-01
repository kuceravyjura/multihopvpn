# Postmortem: AdGuard Home used as an open DNS resolver

**Status:** resolved; every action item closed by 2026-11-24 · **Severity:** medium. No data
loss, but the server was used against third parties.

## Summary

AdGuard Home on Server 2 answered plain DNS (port 53) from any address on the internet. Bots found
it and sent large volumes of queries, most likely spoofed ones for DNS amplification attacks.
Plain DNS to the outside was switched off, and AdGuard served only DNS-over-HTTPS from then on.
The incident happened before this repository existed, so it has no exact timeline. It was the
reason the project began with an inventory, a default-deny firewall and monitoring.

## Timeline

| When | What |
|---|---|
| before 2026-11 (exact date not recorded) | AdGuard installed on Server 2, listening on all interfaces, no firewall |
| same period | Abuse noticed by its symptoms (load, traffic), not by an alert; plain DNS disabled in AdGuard, DoH kept on :3452 |
| 2026-11-21 | Inventory: verified from outside that port 53 times out; found the AdGuard UI (3000) public and DoT (853) open to anyone |
| 2026-11-22 | `firewall` role live: default deny, management ports only over the tunnel |
| 2026-11-22 to 24 | AdGuard config from code: client allowlist, DoH and DoT for known ClientIDs only, UI over the tunnel only |

## Root cause

AdGuard listened on `0.0.0.0:53` with no firewall in front and no client allowlist. An open UDP
resolver lets an attacker forge a victim's address as the source; small queries produce large
answers sent to the victim. Internet-wide scanners find open resolvers within hours.

## What went well

- The problem was noticed and the service was closed.
- The 3x-ui panels were on non-default ports with random paths and were not hit.

## What could have gone better

- No firewall policy existed, so one application setting was the only protection.
- No monitoring: the abuse was noticed by its symptoms, not by an alert.
- Nothing recorded what was exposed, so the open UI and DoT were found only weeks later.

## Action items

| Action | Status |
|---|---|
| Default-deny firewall (nftables, own table); port 53 not reachable from outside | **done** 2026-11-22 ([ADR 0002](../adr/0002-firewall-own-nftables-table.md)) |
| AdGuard answers only an allowlist: localhost, private ranges and known ClientIDs; rate limit, `refuse_any` | **done** (`adguard` role) |
| DoH and DoT restricted to known ClientIDs | **done** (`adguard` role, [runbook 05](../runbooks/05-moscow-dns-via-adguard.md)) |
| AdGuard web UI (3000) reachable over the management tunnel only | **done** 2026-11-24 |
| Alerts on a down service, failed public probe, memory and disk, from the other server | **done** ([runbook 07](../runbooks/07-monitoring.md)) |
| External port scan (`nmap -Pn -p-`) as part of every firewall change | **done** ([runbook 02](../runbooks/02-firewall-change.md)) |
