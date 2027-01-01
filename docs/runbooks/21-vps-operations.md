# Runbook 21: reboot a VPS from Telegram

The owner and every active, owner-approved operator can reboot any of the three
VPS hosts once the feature is enabled. Choose one host per request. Operators
still manage only their own VPN clients under [runbook 13](13-users-from-telegram.md).
Server 2's closed enrollment applies to new VPN profiles. It can still be a
reboot target while it is in service.

A guarded rollout keeps reboot disabled until the owner confirms the release.
The release helper publishes only its committed ID in /etc/homelab-reboot.committed.
A missing or mismatched ID blocks dispatch. Never create the file manually.
Arming the next release removes the ID. Rollback restores the previous snapshot.
Use the explicit reboot_endpoint tag for installation. Ordinary site runs skip it.

## Grant and revoke access

The owner sends `/invite` in a private bot chat. Send the one-time link to the
intended person within 24 hours, confirm their identity separately, then approve
the request. Treat approval as permission to interrupt service on any VPS.
Use `/operators` to review pending requests and revoke an operator. Revocation
blocks unused reboot confirmations and future requests. An issued reboot can
still proceed. The owner's access to the operator's existing VPN clients
follows runbook 13.

## Reboot one host

1. Check the maintenance window, tell affected users, and keep the provider
   console available. From `/menu` in your private chat, open server operations,
   select the host and choose Reboot. Review the target and confirm within
   60 seconds, or cancel. The button belongs to the requesting chat and can be
   used once. A bot restart clears unused confirmations.
2. Wait for the result. The bot reads the current boot ID before dispatch,
   records the intent, and requests a graceful systemd reboot. There is one
   pending confirmation and one verification at a time across all hosts. The
   shared cooldown starts at dispatch intent and defaults to 30 minutes.
3. Check the result in reboot history. Recovery requires a changed boot ID,
   uptime and healthy required services. For Servers 1 and 3 it also requires
   fresh expected monitoring scrapes and a successful relay traffic probe.
   Server 2 uses its local service checks. A changed boot with failed checks
   is partial recovery. A timeout leaves the result unconfirmed. An SSH drop
   at dispatch can be expected. Check the journal and console before any retry.

Server 3 hosts the bot and monitoring. During its reboot, use the independent
provider console if Telegram or management access goes quiet. Verify Xray and
the panel, management access, and the affected VPN or DNS path. For Servers 1
and 3 also confirm a working relay and run `python3 scripts/ci-health.py
--after-start --minutes 5` from an authorized controller. A reachable host or a
Telegram acknowledgement alone is insufficient to declare recovery.

## Verify Server 3 from Server 1

Before enabling reboots, provision a dedicated monitoring identity on Server 3
for the existing TCP 8443 VLESS Vision inbound. Keep its parameters in the
encrypted `vault_s3_direct_probe` mapping (`uuid`, `public_key`, quoted
`short_id`, `server_name`, optional `fingerprint` and `spider_x`). Never reuse
a customer profile. Check time synchronization on both servers. The check
assumes their clocks differ by less than five seconds.

After approval, set `s3_direct_probe_enabled` on Server 1 and apply only
the `s3_direct_probe` tag to `s1-msk` with site.yml. Ordinary runs skip this
role. Every 45 seconds the timer starts a fresh loopback-only Xray client.
It checks an IPv4 HTTPS request to Cloudflare through Server 3. Confirm the
dedicated client's byte counters increase and inspect the following series
with `job="node",host="s1-msk"` in Prometheus.

- `homelab_s3_direct_success` requires a valid TLS trace.
- `homelab_s3_warp_success` also requires WARP on or plus.
- `homelab_s3_direct_timestamp_seconds` records the start of that check.

Server 3 must pass these checks both before dispatch and during recovery.
A missing or duplicate series, a future timestamp, a sample at least 120
seconds old or a check started within five seconds of boot blocks confirmation.
A new scrape of an old file does not count. Failure of the trace site itself
can leave recovery unconfirmed. This sample covers one path from Server 1,
not all clients, DNS routes or IPv6. To remove the probe, disable reboots
first, apply the same tag with the probe disabled and revoke the test identity.

### Interpret SSH disconnects

A per-connection sshd process can exit 255 after delivering a successful
command result. Check the unit journal and the client result together.
Completed instances are collected, including failed ones. A client exit 255
during dispatch leaves the outcome uncertain. Never replay the command.
Wait for the boot ID and traffic checks or inspect the provider console.

## Keep the feature disabled until approved

The default `reach_bot_reboot_enabled: false` gives the bot no reboot targets on a
fresh deployment. Use an isolated staging inventory, synthetic operators and
disposable keys for all pre-approval tests. The endpoint role requires the VPS
inventory names `s1-msk`, `s2-lt` and `s3-nl`. For a live staging test use those
aliases in a separate inventory pointing only at disposable guests. Keep
production IPs, credentials and notifications out of it.

For an approved infrastructure rollout, set the same selection on all participating hosts. The bot remains disabled. Only after separate activation approval set `reach_bot_reboot_enabled: true` for the guarded bot rollout; do not store that override in ordinary CI variables.
Use the following schema in the encrypted Ansible vault. Values shown here are
placeholders. Keep the private key and decrypted variables out of Git and logs.

```yaml
bot_reboot_hosts: [s1-msk, s2-lt, s3-nl]
vault_reboot_public_key: "ssh-ed25519 <dedicated client public key>"
vault_reboot_private_key: |
  <matching OpenSSH private key for unattended use>
vault_reboot_host_keys:
  s1-msk: "ssh-ed25519 <Server 1 host public key>"
  s2-lt: "ssh-ed25519 <Server 2 host public key>"
  s3-nl: "ssh-ed25519 <Server 3 host public key>"
```

Obtain each host key from `/etc/ssh/ssh_host_ed25519_key.pub` via the provider
console or an independently verified admin connection. Verify each fingerprint
and strip comments from the public key lines. The bot pins each destination
separately, including Server 1 behind Server 3's reverse port. A replaced host
key needs independent verification before updating the vault and redeploying.
The bot loads its dedicated private key through a systemd credential. The
source file on Server 3 is root-only. The key has only `status` and graceful
`reboot` on the dedicated management socket. The forced command rejects other
commands, and SSH disables forwarding and PTY allocation.

### Preflight and staging evidence

1. Pause concurrent changes, record the prior revision and verify independent
   access to all three consoles. Check one active Telegram poller, working
   management access, the baseline relay and fresh scrapes. Record current
   per-host archive times, the latest off-host kit upload and the last completed
   restore drill in UTC. Verify all three archives, including Server 2 while it
   serves clients, and keep a private copy of Server 3's operator state.
2. Review the endpoint, firewall, reverse routing and bot changes together.
   The endpoint binds WG-MGMT TCP 9228. Server 3 reaches Server 1 through its
   reverse listener on 19228, Server 2 over wg-mgmt and itself locally. Check
   that the public rules and regular SSH are unaffected. The deployment loop
   skips Server 2 and firewall changes. Apply the approved endpoint and
   firewall tags explicitly on Server 2. The scheduled pull now includes it.
   For a manual pull use `./scripts/Backup-Vps.ps1 -Latest -Hosts vps1,vps2,vps3`. Use the firewall
   rollback and disarm procedure in [runbook 02](02-firewall-change.md).
3. From the repository root, run
   `python3 -B ansible/roles/reach_bot/tests/test_reboot.py`,
   `python3 -B ansible/roles/reach_bot/tests/test_callbacks.py` and
   `python3 -B ansible/roles/reach_bot/tests/test_roles.py`. On the isolated
   guests, check that the pinned client can read status, and that a wrong key,
   a wrong pin, shell, PTY and forwarding attempts are rejected. Check that
   the operation ports are closed from the public side. Verify that a stranger,
   a group chat, a revoked operator and reused or expired confirmations cannot
   dispatch. Check that two active operators can independently select each of
   the three targets while the shared cooldown is enforced.
4. Rehearse a complete reboot, an unhealthy return, a lost SSH response and a
   bot restart during verification in staging. Verify there is one dispatch
   and that the owner and current operators receive the recorded final result.
   Rehearse disabling the feature with the console as fallback. Record the
   results and remaining gaps. This runbook makes no production readiness claim.

## Disable access or recover from a failure

For a compromised operator, the owner should revoke the account from a trusted
session and review the latest reboot history and VPN changes. Escalate a possible
bot-host or reboot-key compromise to the independent console. Stop and disable
`homelab-reboot.socket` on all affected targets and remove the dedicated
authorized key from `/etc/ssh/homelab-reboot.keys`. Rotate the dedicated key
before considering re-enablement. Check current boot IDs independently and
review any command that may already have been issued.

For rollback, set `reach_bot_reboot_enabled: false` and redeploy the guarded bot play on
Server 3. The host list alone does not remove a previously installed endpoint.
Disable its socket and remove the key on every target, then restore the previous
firewall and Xray reverse configuration one host at a time. Use the console if
the tunnel fails. Verify the operation ports are closed, ordinary management
and the relay are working, and there is one Telegram poller. Preserve the
private audit files before reverting any bot code. Remove the dedicated
sudoers grant, SSH socket units and key material on decommissioning.

Restore with the bot stopped. Server 3's authoritative `operators.json` and
`reboots.json` belong under `/var/lib/private/homelab-reach-bot/` on the active
bot host. Verify backing path, ownership and restricted file mode. Check that a
fresh archive captures the journal after its first write. Compare restored
operators, pending approvals and invites against changes since the archive,
especially revocations, before starting the bot. Review in-flight journal
records with the provider console. Restore permits status verification and
final notification delivery. Never replay a reboot command from a restored
journal, including an intent with no recorded dispatch result.

Install the updated recovery kit before running `homelab-kit verify`.
It checks all three hosts, a database age of at most 48 hours and the
Server 3 operator file. After the first reboot operation, require the
journal with `REQUIRE_JOURNAL=1 homelab-kit verify`. Verification covers
the journal envelope. Use the controller tests to verify replay handling.
Weekly retention now previews grouping by host and tags. Review the dry
run before approving any removals. Storage use can grow in the meantime.

See the [29 December recovery drill](../tests/2026-12-29-recovery.md) for
archive coverage and unverified checks. Keep original timestamps when restoring
recovery metrics, one current series per metric as in
[runbook 20](20-monitor-handoff.md). Let the next successful kit upload advance
the upload metric. Advance the drill metric only after a completed restore drill.
