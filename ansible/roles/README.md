# Roles

Every role is applied by `site.yml` (the fleet's by `fleet.yml`) and is switched on per host or group in the inventory.
New roles and upgrades run in the lab first (runbook 15), then go through a pull request.

| Role | Runs on | What it does | Why / how |
|---|---|---|---|
| **Base** | | | |
| `common` | servers, lab | Base packages, unattended upgrades, journald cap, BBR, optional zram swap | |
| `hardening` | servers, lab | Admin user `ops` with sudo, key-only SSH, root login closed | runbook 01 |
| `wg_mgmt` | servers, PC | Management WireGuard network (`wg-mgmt`), peers built from the inventory | ADR 0001 |
| `firewall` | servers, lab | nftables in its own `inet homelab` table, default deny, auto-rollback if SSH is lost | ADR 0002, runbook 02 |
| **VPN** | | | |
| `xui` | servers | Pinned 3x-ui release (checksum checked), restore from backup when the host has none | ADR 0003 |
| `xui_config` | servers | Panel structure from code: login, inbounds, relay, routing, WARP; keys generated once and kept | ADR 0011 |
| `certs` | servers | Public certificate per server (acme.sh: domain or IP address; self-signed in the lab), readers restarted at night | runbook 17 |
| `sub_front` | entry | Subscription front: nginx on loopback, reached only through the VLESS tunnel; maps each person's token to their backend (3x-ui today, another one for moved people) | ADR 0015 |
| `geodata` | entry | Nightly block-list refresh, tested before Xray restarts, rolled back on failure | ADR 0008 |
| `adguard` | exit | AdGuard Home: DoH/DoT/DoQ for known clients only, plain DNS closed to the internet | runbook 05 |
| `decoy_site` | exit | nginx with a small generated website: the relay's Reality camouflage and DoH front | ADR 0006 |
| `dns_identity` | lab | Per-user DNS identity (deferred; removes itself where switched off) | ADR 0004 |
| **Backups** | | | |
| `backup` | servers | Nightly archive of panel database, configs and certificates, kept 7 days | runbook 04 |
| `recovery_kit` | PC | Encrypted, versioned kit on Google Drive (restic) | runbook 08 |
| **Monitoring** | | | |
| `node_exporter` | servers | Host metrics, on the management address only | runbook 07 |
| `blackbox_exporter` | servers | Probes the other server's public services and certificates | ADR 0005 |
| `monitoring` | exit | Prometheus + Alertmanager, alerts by Telegram | ADR 0005 |
| `watcher` | entry | Dead man's switch for the monitoring itself (ntfy) | ADR 0005 |
| `grafana` | PC | Dashboards over the management tunnel | runbook 07 |
| `reach` | servers | Website reachability agent: direct, through users' routing, from abroad | ADR 0007 |
| `reach_bot` | exit | Telegram bot: `/check`, users and configs | ADR 0007, 0010 |
| `xui_exporter` | servers | Traffic per user from the panel database (read-only) | ADR 0009 |
| **Fleet** (`fleet.yml`, ADR 0014) | | | |
| `fleet_tunnel` | fleet | `wg-fleet` management tunnel: the panel is the hub, nodes make their own keys and dial it | ADR 0014 |
| `ssh_ca` | fleet | SSH by certificate only: trusts the user CA, host certificate signed on the controller | ADR 0014 |
| `docker_host` | fleet | Docker and Compose from Debian's own packages | ADR 0014 |
| `remnawave_panel` | fleet panel | Remnawave panel (pinned images, secrets made on the host), an API token, then the fleet's structure from the inventory: profiles, squads, relay user, nodes, hosts | ADR 0014 |
| `remnawave_node` | fleet nodes | Remnawave node agent with Xray; its port on `wg-fleet` only | ADR 0014 |
| **CI** | | | |
| `gha_runner` | CI runner | Pinned GitHub Actions runner (applied by `ci.yml` inside the runner) | ADR 0012 |
