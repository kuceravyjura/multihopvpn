# Monitoring handoff and rollback, 27 December 2026

The first rehearsal on 21 December exposed a Grafana upgrade failure.
The play returned success, then Grafana 13.4.0 exited with
`data source with the same uid already exists`. The same run showed
that CI could pass with a relay sample from before the restart.

## Repeat run

Followed [runbook 20](../runbooks/20-monitor-handoff.md) on four Debian
guests under Hyper-V. The exit had 1 GiB of RAM and 256 MiB of zram.
The home guest ran Grafana 13.4.1 with its database on tmpfs. The
database survived service restarts throughout the test.

| Check | Before | After handoff | Server 2 paused |
| --- | --- | --- | --- |
| Grafana source URL pointed to | Server 2 | Server 3 | Server 3 |
| Fresh successful targets via Grafana | 11/11 | 9/9 | 9/9 |
| Bot and notification sender | Server 2 | Server 3 | Server 3 |
| Independent watcher | Server 3 | Server 2 | Unavailable |

Grafana kept the same record (ID 1, UID `prom-s2`) and display name.
The proxy query counted only samples less than 75 seconds old.
During cutover the relay probe returned success while only six targets
had reported. The new CI check waited twice before passing. The old
eleven-target configuration also failed the new check as expected.

The play refused missing operator state. The transfer helper rejected
a running source and a second copy to an occupied destination. The bot
read the entry panel, answered the operator menu and owner commands,
and created an invite on Server 3. A synthetic alert reached the local
receiver with Server 2 paused. The kit report advanced on Server 3
without changing the restore drill timestamp.

## Rollback

The restored operator file matched the latest copy byte for byte.
The new invite survived. Server 2 resumed polling and delivered the
rollback alert. Its temporary watcher was disabled. Server 3 returned
to loopback collection with a null receiver and its watcher reported
zero failures. Both collectors returned to 11/11. Grafana read 11/11
through the original record on Server 2. Each recovery metric appeared
once. The next kit report advanced only the upload timestamp.

WireGuard and VLESS returned HTTP 200 from both test sites before,
during and after the switch, with Server 2 paused and after rollback.
Relay traffic counters increased in each test. These were new
connections. An uninterrupted call was outside the test.

## Scope

The lab used synthetic accounts, a WireGuard management network and
a TCP forwarder for the reverse path. An SSH wrapper mapped the state
transfer to the lab guests. The bot and Alertmanager used a local HTTP
receiver. The home guest ran the CI script and the SSH report from
the rendered kit script. The test excluded GitHub runner connectivity,
real Telegram delivery, cloud uploads and production user migration.
