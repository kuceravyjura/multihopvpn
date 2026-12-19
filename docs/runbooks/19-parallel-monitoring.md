# Run a second monitor on Server 3

Server 2 keeps sending alerts. Grafana, the Telegram bot, the independent
watcher, backup reporting and CI keep using it. Server 3 gets its own
Prometheus database, Alertmanager with a null receiver and a reach agent.
The relay traffic probe runs on Server 1 through its existing blackbox
exporter. While both monitors run, that probe runs twice as often in total.

## Check the proposed configuration

From `ansible/`, with the home inventory and vault available, run
`ansible-playbook parallel-monitoring.yml`. The default run validates the
templates on the controller and skips both installation roles. The playbook
is separate from `site.yml`. The ordinary deploy workflow cannot start it.

## Start the comparison

After production approval, confirm recent backups and a working relay.
Check that Server 3 has no existing Prometheus, Alertmanager or reach
installation to overwrite. Record available memory, swap and free disk.
Run `ansible-playbook parallel-monitoring.yml -e parallel_monitor_apply=true`.
No firewall changes are needed. Prometheus and Alertmanager listen on
loopback. The reach agent binds to the management address.

Allow two minutes for fresh samples. Forward the new monitor locally with
`ssh -N -L 127.0.0.1:19090:127.0.0.1:9090 vps3`. From the repository root
run `python3 scripts/ci-health.py --prometheus http://127.0.0.1:19090 --minutes 0`.
Also check the [targets](http://127.0.0.1:19090/targets) directly. A passing
probe alone cannot establish that every exporter is present.

- Expect 11 healthy targets across three nodes, three panel exporters,
  two reach agents, one relay probe, Prometheus and Alertmanager.
- Check that the relay probe returns 1, Watchdog fires and Alertmanager
  is connected. Compare entry and user reachability with Server 2.
  Direct reference results can differ between Lithuania and the Netherlands.
- Check a working client, kernel OOM counters and memory pressure under
  normal traffic. Leave the original monitor in service during the comparison.

## Stop the comparison

If the relay degrades or the new services compete for memory, run
`ssh vps3 'sudo systemctl disable --now prometheus prometheus-alertmanager homelab-reach'`.
This leaves the packages, configuration and metrics on disk. Verify the
original monitor and check client traffic again. Reverting the playbook
alone does not stop an installed service.

Moving alert delivery, the watcher, dashboards, backup reports, CI or the
bot requires a separate cutover. Keep Server 2 available for existing users.
