# Move monitoring and the Telegram bot to Server 3

Server 3 already collects its own history (runbook 19). Keep that database.
Server 2 retains its history and client profiles while the lease lasts.
The bot will manage Server 1 only. This procedure neither transfers VPN
profiles nor opens a public listener. Existing Server 2 profiles stop
working when the host goes away.

## Before the maintenance window

Keep automatic deployment pending. Use one controller and stop concurrent
deployments. Record the previous revision. Run from the permanent checkout,
so the recovery kit still finds the local backups. Use the home inventory
and vault, and verify both SSH host keys over the management network.

1. Run `ANSIBLE_SSH_EXECUTABLE=/bin/false ansible-playbook validate-handoff.yml`
   from `ansible/` with the vault. Check the latest off-host copies for all three hosts, including the bot's
   private operator state. Request Server 2 explicitly with
   `scripts/Backup-Vps.ps1 -Hosts vps2`. Save the old access sheet.
2. Confirm both monitors see the relay and all 11 existing targets. Confirm
   Server 3 has only the null receiver. Record the latest recovery kit
   upload and restore drill timestamps. Preserve their original values
   when moving the two node exporter text files to Server 3.
3. Review the Server 3 firewall diff manually. Port 9090 must be reachable
   over wg-mgmt only. Keep the public rules and relay ports unchanged.
   Verify Server 1's panel token and reverse management path. Keep the
   original alert sender and bot available for rollback.

## Cutover

After approval, work from WSL. Commands below use the repository root
unless they start with `ansible-playbook`, which runs from `ansible/`.

1. Pause operator changes. Stop the old watcher timer on Server 3 and wait
   for its service to finish. On Server 2 run
   `sudo systemctl disable --now homelab-reach-bot prometheus-alertmanager`.
   Verify both are inactive and disabled. Leave the panels alone.
2. Run `python3 scripts/handoff-state.py --copy-stopped`. It checks the
   source units, copies operators, pending approvals and invites in memory,
   refuses existing destination state, then verifies the bytes. If it fails,
   investigate before restarting either bot.
3. Run `ansible-playbook site.yml -l s3-nl --tags firewall` and verify fresh
   management SSH. Run `ansible-playbook site.yml -l s3-nl --tags monitoring,reach`.
   This replaces the loopback-only collector settings, enables Telegram
   delivery, removes the old watcher and starts the bot. Do not run the
   parallel playbook again.
4. Check nine active targets (two node, two panel, two reach, one relay
   probe, Prometheus and Alertmanager). Verify Watchdog in Alertmanager.
   Run `python3 scripts/ci-health.py --after-start --minutes 5` to require
   a successful scrape of each target since the check started.
   Verify a single bot poller, operator access, /sites, /check, and a known
   Server 1 connection. Check delivery with an approved notification test.
5. Run `ansible-playbook site.yml -l s2-lt --tags watcher` for temporary
   oversight. Check the timer and last result. Keep the old Prometheus
   available for historical queries. Its local Alertmanager is now stopped.
6. Apply `ansible-playbook site.yml -l vm-ctl --tags grafana,recovery_kit`
   as the normal home deployment user with local privilege escalation.
   Keep the existing Grafana name `Prometheus (Server 2)` and UID `prom-s2`.
   Renaming it during provisioning can stop Grafana from starting. Check
   the URL under Connections and query `up` in Explore. Expect Server 3
   and nine fresh targets. Verify the next successful recovery kit
   upload updates Server 3. Confirm the CI runner can reach the new monitor
   before releasing ordinary deployments.

## Rollback

Keep the previous checkout available. On Server 2 run
`sudo systemctl disable --now homelab-watcher.timer`. Wait for
`homelab-watcher.service` to finish. Check that the timer is disabled
before a reboot can start it again.
Disable and stop the bot and Alertmanager on Server 3. If operator state
changed, preserve both copies and restore the latest verified state to
Server 2 with the original permissions before enabling its bot. Never run
both pollers. Re-enable Server 2's original Alertmanager and bot, verify
the relay and operator list, then restore Server 3's parallel configuration
and watcher from the previous revision. Restore home and CI destinations
and the previous firewall policy. Keep new operator state out of Git.

Pause recovery reporting until the home destination points to Server 2.
Compare the values of `homelab_kit.prom` and
`homelab_restore_drill_last_timestamp_seconds.prom` in
`/var/lib/prometheus/node-exporter` on both servers. For each file, keep
the newest verified timestamp on Server 2. Preserve the value, install
via a temporary file and rename, then archive Server 3's file outside
the collector directory. Server 2 scrapes both hosts. Leaving both files
in place can trigger a stale backup alert even after a successful upload.
Check that each metric returns exactly one series from Server 2 and that
the next report advances its timestamp. Use the previous revision's
CI health check against the restored eleven-target configuration.

## Before the lease ends

The temporary watcher disappears with Server 2. Record the monitoring gap
if there is no replacement. Review any remaining direct VLESS clients,
remove obsolete management peers and the old source-address exception
on Server 1 before address reassignment. Retire the legacy inventory
entry and its panel links after preserving the final backup. Until then,
generate the private access sheet while all three hosts are reachable.
