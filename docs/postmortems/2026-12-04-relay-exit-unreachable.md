# Postmortem: Production relay exit became unreachable

**Incident:** 2026-12-03 to 2026-12-04. **Outcome:** traffic restored through a replacement exit.

## Impact

The entry server could no longer establish new TCP connections to its relay exit. Existing
connections carried traffic until the entry rebooted. After that, users lost the relay path
for traffic that depended on it. Monitoring and bot access to the entry also degraded because
they used a management link between the same servers.

The recovery changed the relay behind the entry. Users retained their existing entry profiles,
and the former exit kept its own users. No panel database was migrated for this cutover.

## What happened

| When | Observation or action |
|---|---|
| December 3, evening | New TCP connections from the entry to the exit stopped succeeding. ICMP still passed and two established TCP connections continued carrying relay traffic. The management tunnel stopped handshaking later that evening. |
| Overnight | An entry reboot closed the established connections. The relay could no longer reconnect. |
| December 4, early afternoon | Ansible provisioned a new exit from a clean cloud image. The first run exposed differences the lab had missed, including a DNS stub listener and a certificate hook that expected nginx to exist. After the fixes, provisioning succeeded and a repeat run reported zero changes. |
| December 4, 14:35 local time | The entry switched its relay to the replacement exit. The status check recorded working relay traffic and service access through the entry. |
| December 4, later | The replacement exit's firewall was reapplied and its rollback timer was disarmed. Monitoring was added for the replacement. A subsequent change restored monitoring and bot access to the entry over the relay. |

## Cause and contributing factors

The confirmed failure was loss of new connections on the entry-to-exit path. The records do
not establish why the path was filtered. Regular management probes and direct WireGuard
traffic were considered possible contributors. The management and relay paths shared the same
failure domain, so losing connectivity affected both users and visibility into the incident.

During recovery, the replacement exit's firewall rollback timer elapsed because it had not
been disarmed. This left additional listeners reachable for about two hours. The follow-up
check caught the difference between the intended firewall policy and the rules actually
loaded on the host.

## Follow-up

- Keep client profiles stable when replacing an exit. Validate a real client through the existing
  entry after changing the relay.
- Verify the management connection after applying firewall rules, disarm the rollback timer,
  then check exposed listeners from outside the host.
- After a failed first apply, verify that running services loaded the configuration already
  written to disk. A later zero-change run does not establish that a reload took effect.
- Keep the replacement exit in monitoring, backups, and CI plans, and confirm that monitoring
  and bot access survive the new routing arrangement.

[Exit rebuild test log](../tests/2026-12-04-s3-exit-drill.md) ·
[Cutover and follow-up checks](../status/2026-12-04-state-and-drift.md) ·
[Monitoring decision](../adr/0005-monitoring-placement.md)
