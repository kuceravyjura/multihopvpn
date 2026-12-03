# ADR 0011: panels built from code, keys generated per build

**Status:** accepted; proven in the lab 2026-11-30 (two empty Debian 13 VMs → working chain in one
run, 9 min; runbook 15). Production adopted 2026-11-30: both panels matched the code, the role is
on for Server 1 and Server 2 (first runs: 0 changes, no restart). Replaces the "backups own the state" part of ADR 0003 for the
panels' structure; users stay as ADR 0003 and ADR 0010 describe.

## Context

Ansible installs 3x-ui, but everything inside the panels came from clicks and survives only in
the database backups: the relay pair between the servers, the user-facing VLESS inbounds, the
routing (relay list, Russia's block list, DNS through AdGuard), the WARP exit, panel settings.
A server can be restored from its backup, but nobody can say from the repository what a server
is, and two empty machines cannot become a working chain without a backup of the old ones.

The secrets in those panels (Reality keys, the relay UUID, the WARP account, panel logins and
API tokens) were kept out of git on purpose (ADR 0003). Options for where they come from:

1. **Copy production's into the vault.** A rebuild keeps every user config valid, but the repo
   then carries every key forever, and a lab build is tied to one set of hand-made values.
2. **Generate them on every build.** No panel secret in git, nothing hand-made to carry around.
   A server rebuilt *from code* gets new keys, so its users need new configs.

3x-ui 3.11 exposes everything needed through its API: inbounds, the Xray template
(`/panel/api/xray/update`), panel settings, WARP registration, new X25519 keys and UUIDs, scoped
API tokens (also from the CLI: `x-ui setting -getApiToken`).

## Decision

**Code owns the structure, the panel owns the people, and keys are made on the server.**

- **In code** (`host_vars`, no secrets): panel port, path and certificate; the *infrastructure*
  inbounds (Server 1: user VLESS 8443 and XHTTP 11139, the local probes 10808 (users'
  routing) and 10809 (always the relay, ADR 0012 amendment); Server 2: relay 1111,
  user VLESS 8443) with their transport and camouflage settings; outbounds, routing and DNS as a
  template; the WARP exit; AdGuard's base configuration.
- **Generated on first build, then kept:** Reality key pairs and short IDs, the relay UUID, the
  WARP account, panel login, API tokens. The apply step creates them only for an inbound or
  setting that does not exist yet and never replaces existing ones. The relay pair is wired up
  inside one playbook run: Server 2 makes the relay inbound, the playbook reads its public key and
  UUID back and writes them into Server 1's outbound.
- **Not in code:** users. Clients on the user inbounds and the per-user WireGuard inbounds come
  from the Telegram bot (ADR 0010); the apply step never touches a managed inbound's client list
  and never deletes an inbound it does not manage. A fresh build gets one test client.
- **Through the panel's API** on the server itself, with `--check` showing differences and
  changing nothing. Xray restarts only when the template changed (inbounds apply live).
- **Disaster recovery is unchanged:** a dead server is still restored from its backup database
  (keys and users kept, runbook 04). Building from code is for new or test servers, and the
  check that the code still describes production.

## Consequences

- The repository describes both servers; `--check` against production shows drift (anything
  clicked in the panel that the code does not know).
- No panel secret in git; the vault keeps only what cannot be generated (server addresses,
  domains, the Telegram token).
- Production keeps its current keys: they already exist, so the apply step leaves them.
- A server rebuilt from code instead of from its backup means new configs for its users.
- The bot's panel tokens are minted per build and handed to the bot by the playbook, no longer
  copied into the vault by hand.
- Proof wanted before production adopts it: two empty VMs become a working two-hop chain in one
  run, twice in a row; then `--check` shows no structural difference on Server 2 and Server 1.

## Amendment 2026-12-03: WARP outbound in the panel's own shape

The template wrote WARP as copied in November (`settings.domainStrategy: ForceIPv4`, MTU 1280, no
`reserved`). Since Xray 26.9.30 that key is removed and silently ignored; the endpoint lookup is
`streamSettings.sockopt.domainStrategy` (3x-ui 3.11.0, `buildWarpOutbound` in `WarpModal.tsx`).
Xray could then resolve Cloudflare's endpoint over IPv6, and Server 2's half-configured IPv6
dropped the handshake: its 8443 users had no IPv4 for about ten days, and a deploy that put the
old shape back broke it again (2026-12-03). The lab never failed: no IPv6 at home.

Now the template builds exactly the panel's shape (`sockopt` and `targetStrategy` `ForceIPv4v6`,
MTU 1420, `reserved` = the account's `client_id` bytes, `noKernelTun`), the facts keep `reserved`,
and a new registration derives it as the panel does. When 3x-ui is upgraded, compare this shape
with that version's `buildWarpOutbound` first.
