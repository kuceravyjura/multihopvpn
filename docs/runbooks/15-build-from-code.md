# Runbook 15: build both servers from code (lab)

**Result:** two empty Debian 13 VMs become a working two-hop chain in one Ansible run, with no
backup and no clicks in a panel (ADR 0011). First full run 2026-11-30: **9 min 3 s**; with AdGuard
the same day: **9 min 18 s**; with the test user: **9 min 41 s**, after which a client using the
generated VLESS link and WireGuard config reached the internet through the chain. A second run
changes nothing except closing root's SSH key login.

| VM | Plays | Size | Address |
|---|---|---|---|
| `vm-entry` | Server 1 (entry, group `xray_entry`) | 1 vCPU, 512 MB | 192.168.0.71 |
| `vm-exit` | Server 2 (exit, group `xray_exit`) | 1 vCPU, 1 GB | 192.168.0.72 |

Group `lab` (`inventories/home/group_vars/lab.yml`): no management tunnel (the LAN plays its part, and the real
servers' peer lists stay as they are), no dead-man switch, `xui_config_enabled: true`.

## 1. The VMs: made from code every time (since 2026-12-02)

The lab VMs are not installed or reset by hand any more: `homelab-vms/New-LabFleet.ps1` makes
them from Debian 13's cloud image with cloud-init, in about a minute for both (ADR 0014 step 1).
Before that they were installed from the netinst ISO and reset to a `clean-install` checkpoint as
administrator (~10 minutes per test).

First builds on them, 2026-12-02 (`lab-build` in CI): both VMs up in 74 s; `home` built in
7 min 42 s ([run 46745851955](https://github.com/kuceravyjura/multihopvpn/actions/runs/46745851955)),
`fresh` (the generator) in 6 min 56 s ([run 46748089338](https://github.com/kuceravyjura/multihopvpn/actions/runs/46748089338));
both: second run only SSH hardening, real client through both hops passed. The same build on the
ISO-installed VMs took 14 min 42 s.

Once per PC:
1. Your Windows user in "Hyper-V Administrators" (administrator PowerShell, then sign out and in):
   ```powershell
   Add-LocalGroupMember -SID S-1-5-32-578 -Member $env:USERNAME
   ```
2. The router's DHCP pool leaves `.2–.99` free (here: `.100–.254`): lab addresses are fixed.
3. The base image (WSL, `qemu-utils` installed), SHA-512 checked against Debian's list:
   ```bash
   B=https://cloud.debian.org/images/cloud/trixie/latest; cd /mnt/h/Hyper-V/Lab/base
   curl -fsSLO "$B/SHA512SUMS"; curl -fsSLO "$B/debian-13-genericcloud-amd64.qcow2"
   grep -E ' debian-13-genericcloud-amd64\.qcow2$' SHA512SUMS | sha512sum -c -
   cp debian-13-genericcloud-amd64.qcow2 /tmp/d.qcow2 && qemu-img resize -q /tmp/d.qcow2 10G
   qemu-img convert -O vhdx -o subformat=dynamic /tmp/d.qcow2 debian-13-genericcloud-amd64.vhdx
   ```
   A newer image later: replace the file, then recreate the VMs (their disks are differencing
   disks on it).

| VM | Plays | Size | Address |
|---|---|---|---|
| `vm-entry` | Server 1 (entry, group `xray_entry`) | 1 vCPU, 512 MB | 192.168.0.71 |
| `vm-exit` | Server 2 (exit, group `xray_exit`) | 1 vCPU, 1 GB | 192.168.0.72 |

(`homelab-vms/lab-pair.psd1`.) Each VM: a differencing disk on the base image, a cloud-init ISO
(name, fixed address, root's SSH keys = `admin_ssh_public_keys`, so the CI runner's key too;
password login off), Secure Boot. The script refuses an address that already answers and removes
only VMs it made.

## 2. Build (every test)

Fresh VMs (normal PowerShell, no administrator):
```powershell
.\homelab-vms\New-LabFleet.ps1 -Fleet .\homelab-vms\lab-pair.psd1 -Recreate
```
Then either CI (`gh workflow run lab-build`, runbook 16) or by hand from WSL:
```bash
ssh-keygen -R 192.168.0.71; ssh-keygen -R 192.168.0.72      # new VMs, new host keys
cd ansible
ansible-playbook site.yml -l lab -e ansible_user=root -e ssh_permit_root_login=prohibit-password   # new servers: root first
ansible-playbook site.yml -l lab                                                                    # as ops: only closes root login
```

What the run does, in order: base roles (users, SSH, firewall, node exporter), 3x-ui, AdGuard and
the decoy site on the exit, Russia's block list, then `xui_config`:
- AdGuard from `roles/adguard/templates/AdGuardHome.yaml.j2` (`adguard_from_template`): the same
  upstreams, filters, TLS ports and DoH-through-nginx as Server 2; allowed: loopback, private
  ranges, ClientID `srv1-moscow`. Admin login generated once: `/root/.homelab/adguard.json`.
  Compared with Server 2's real config: 20/20 settings identical; only Server 2 has its personal
  parts (4 specific addresses, 1 blocked host, 2 custom rules, 5 named devices, Russian UI);
- each panel gets a new login, secret path and admin API token, kept in
  `/root/.homelab/xui-panel.json` (root only, never in git; `sudo cat` it to log in);
- the exit: WARP account (registered once), relay inbound 1111 with its one client, user
  inbound 8443, WARP routing;
- the entry: user inbounds 8443 and 11139, the probe inbound, routing through the relay; the relay
  outbound is filled from the exit panel's live values (key, short ID, path, client UUID);
- the entry's **test user** (`xui_test_user`, lab only): a VLESS client on 8443 with its `vless://`
  link, and a WireGuard user made by the bot's own code (ADR 0010: its own inbound on a free port
  of the user range, one device). Configs and QR codes in `/root/.homelab/test-user/` and copied
  home to `backups/lab/vm-entry/` (`vless.txt/png`, `wg.conf/png`). Made once, kept afterwards.

## 3. Check

- Ports: entry 8443, 11139, 6902 (panel); exit 80, 443, 1111, 8443, 6903 (panel).
- Relay: from vm-entry, `curl --socks5-hostname 127.0.0.1:10808 https://telegram.org/` → 200, and the
  exit panel's inbound-1111 traffic counter grows (both VMs share the home address, so the
  public IP cannot tell the paths apart).
- Relay-only path: `curl --socks5-hostname 127.0.0.1:10809 https://www.cloudflare.com/cdn-cgi/trace` → 200;
  with the exit's panel stopped it must fail (10809 never leaves directly).
- WARP: exit panel → Xray → outbound `warp` → test (or `POST /panel/api/xray/testOutbound`):
  `warp: on`. The build itself ends with this test (`xui_apply.py test warp`, retried for up to
  3 min): the panel's test often fails its first tries, most likely because it opens a second
  WireGuard session with the same key next to Xray's own; real traffic through WARP is unaffected.
- DNS: from home `https://192.168.0.72:3452/dns-query?dns=…` → 200, other paths → the decoy's 404;
  from vm-entry, `curl https://exit.homelab.test:3452/dns-query/srv1-moscow?dns=…` (certificate
  checked) → 200, and AdGuard's query log shows client ID `srv1-moscow` with the entry's address.
- A real client: Xray in WSL (the binary copied from vm-entry) with the test user's files, SOCKS
  1080 → the `vless://` link, 1081 → `wg.conf`. Through each, telegram.org (relay list) and the
  Cloudflare trace (direct) → 200, and the exit's relay counter grows (2026-11-30: both pass).

## Known gaps (next steps of ADR 0011)

- The entry's DNS **through the relay** cannot work in a LAN lab: the exit's Xray would have to
  connect to its own address, which here is private, and private destinations are blocked on
  purpose (`geoip:private`, freedom's final rules). So in the lab the entry falls back to 1.1.1.1
  after 1.5 s. Production covers that hop every day (the `s2-doh` probe; `srv1-moscow` in AdGuard's
  query log). In the lab the entry also trusts the exit's self-signed certificate
  (`xui_pin_exit_name`), as real servers trust Let's Encrypt.
- Production adopts the role server by server (below).

## Production adoption

A panel that existed before ADR 0011 keeps its login; it only gets a build token and the file the
role reads. The role refuses to take over a panel that has inbounds but no such file.

1. Offline first: `ansible-playbook xui-compare.yml -l s1-msk,s2-lt -e entry_db=… -e exit_db=…` on the
   newest nightly backups → "no differences" for both (2026-11-30: yes; users and routing unchanged
   since 25 Nov).
2. On the server (root): `x-ui setting -getApiToken -tokenName homelab-build -tokenScope admin`
   (rotates only a token of that name; the bot's `homelab-bot` stays), then
   `/root/.homelab/xui-panel.json` (0600) with `base` = `https://127.0.0.1:<webPort><webBasePath>`,
   `port`, `path`, `token`; `password: null` (the login is not stored).
3. `ansible-playbook site.yml -l <host> --tags xui_config --check -e xui_config_enabled=true` → the
   apply step reports no change. In check mode the role only places its script and spec file; the
   WARP test is skipped (a second WireGuard session with the same key could disturb users).

| Server | Login file | `--check` | Role on in normal runs |
|---|---|---|---|
| Server 2 | 2026-11-30 (Xray not restarted; bot token untouched) | no differences | **on** since 2026-11-30 (first run: 0 changes) |
| Server 1 | 2026-11-30 (Xray not restarted; bot token untouched) | no differences | **on** since 2026-11-30 (first run: 0 changes) |

Seen on both: an older admin-scope token besides `homelab-bot` and `homelab-build` (`rutest` on
Server 2, `test1` on Server 1); unknown use, left alone (delete them in the panel if not needed).

## Found by the first builds (fixed)

- x-ui would not start on a fresh server: the unit makes `/etc` read-only (`ProtectSystem=full`)
  and nothing created `/etc/x-ui`. 3x-ui's own installer does; the role now does too.
- The 3x-ui archive unpacked as `ops` (uid 1000 in the archive); now root's.
- `x-ui setting -getApiToken` prints `apiToken: <token>`; the label was stored with the token.
- The relay dials the exit by name: the lab's `.test` name gets an `/etc/hosts` line on the entry
  (`xui_pin_exit_name`), where real servers have DNS.
- 3x-ui 3.11 keeps clients in their own table: a VLESS client sent inside an inbound update is
  ignored. New clients go through `/panel/api/clients/add` (client + inbound IDs). In that table
  `id` is the row number and the VLESS identity is `uuid`: the first test link used `id` and the
  server rejected it silently (debug log: only `firstLen`). The bot only adds WireGuard devices,
  which inbound updates still handle (ADR 0010, tested 2026-11-24).

Since the switch-on, every normal run (`site.yml -l <host>`, or `--tags xui_config`) makes the
panel's structure match the code. Routing, the relay list (vault), camouflage names and the
managed inbounds change through git; users stay with the bot and the panel. Undo:
`xui_config_enabled: false` in the host's settings. Live servers skip the WARP outbound test
(lab only, `xui_verify_warp`).

## Upgrading 3x-ui and AdGuard

Both are pinned in role defaults (`xui_tag` + `xui_sha256`, `adguard_version` + `adguard_sha256`),
and since 2026-12-03 **a merged pin is upgraded by the next deploy** (`xui_upgrade` and
`adguard_upgrade` default to true). The gate is everything before the merge. The panel role works
only with the pinned 3x-ui: on a panel running anything else it stops before reading or writing.
Its API does change between releases (3.11 moved clients into their own table), so every upgrade
is proven on the lab first. **Never use the panels' own "update" buttons** (3x-ui's or AdGuard's):
a deploy would put the pinned version back.

1. **The PR.** Renovate opens it with tag and checksum changed together, 7 days after the
   release (`renovate.json`). By hand, the checksum as GitHub reports it:
   ```bash
   gh api repos/MHSanaei/3x-ui/releases/tags/vX.Y.Z -q '.assets[] | select(.name=="x-ui-linux-amd64.tar.gz") | .digest'
   ```
2. **Lab, from zero:** `lab-build` (home) on the PR's branch: builds with the new version and
   sends a real client through the chain. Read the release notes meanwhile.
3. **Merge, approve the deploy:** Server 2 first, its health check (including real traffic
   through the relay, probe `s1-relay-traffic`), then Server 1. Each upgrade: the release is
   unpacked beside the live one and checked, the database (`/etc/x-ui/x-ui.db.pre-<version>`) or
   AdGuard's config (`AdGuardHome.yaml.pre-<version>`) is copied, the new release is swapped in
   and restarted at once. The previous release stays as `/usr/local/x-ui.prev` /
   `AdGuardHome.prev`.
4. **A run cut off** (hoster outage, runner gone) heals on the next run: no `/usr/local/x-ui`
   means "install again"; a process still running an old binary (`/proc/<pid>/exe` outside
   `/usr/local/x-ui/`, or "(deleted)") is restarted. Tested in the lab 2026-12-03 for both.
5. **After the restart** the role waits ~10 s and fails the run if the service did not stay up
   (same process ID), so a release that won't start stops the deploy at once.
6. **The way back.** New versions migrate their files on the first start, and old versions
   refuse the result (lab 2026-12-03: AdGuard v0.107.71 on a v1.0.0 config, "unknown current
   schema version 35", crash loop). So put the copy back **before** the old binary:
   ```bash
   systemctl stop AdGuardHome && cp -p /opt/AdGuardHome/AdGuardHome.yaml.pre-<new> /opt/AdGuardHome/AdGuardHome.yaml
   systemctl stop x-ui        && cp -p /etc/x-ui/x-ui.db.pre-<new> /etc/x-ui/x-ui.db
   ```
   then revert the PR and deploy (or one server by hand: `-e adguard_version=v<old>
   -e adguard_sha256=<old>`, `-e xui_tag=v<old> -e xui_sha256=<old>`). Changes made in the UI
   or panel after the upgrade are lost with the copy; users made by the bot since then too.
5. **Undo:** a newer panel may have migrated its database, so going back means the old version
   *and* the database from the backup taken in step 4 (runbook 04), not only the old version.

If someone did press the update button: the role stops on that server. Either bring the code to
that version through steps 1–3, or put the pinned version back with the pre-update database.
