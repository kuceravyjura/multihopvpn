# ADR 0010: WireGuard users from Telegram

**Status:** accepted (live 2026-11-24); extended 2026-12-02 with operators (below)

## Context

New users meant clicking through the panel: an inbound, keys, a free port, sniffing, the firewall,
then exporting a config. The users are not technical; in practice WireGuard (WireSock, the official
app) has proven faster and more stable for them than any VLESS client tried (v2rayN, Hiddify,
Karing and others). WireGuard has no subscription mechanism, so a config, once handed out, must
stay valid.

How users are organised today: one WireGuard inbound per person (remark = the person), one client
per device. In 3x-ui 3.11 WireGuard peers are full clients (name, keys, address).

Tested on staging (3x-ui 3.11.0): an inbound added, changed or deleted through the API is applied
**live**, without restarting Xray; its port is bound within 2 s.

## Decision

- **Telegram buttons** in the existing bot (Server 2): `/menu` → ➕ New user (name, server) →
  the bot creates the person's inbound and sends `Name-dev1.conf` and a QR code. 👥 Users: everyone
  with traffic and devices; per user 📱 add device, 🔁 send config, ⏸/▶️ disable/enable,
  🗑 delete (with confirmation).
- **The panel's own API**, with a token of scope **`node-sync`** per server: it can only list,
  add, update and delete inbounds and clients (and restart Xray), not touch settings or logins.
  Created with `x-ui setting -getApiToken -tokenName homelab-bot -tokenScope node-sync`, kept in
  the vault. Calls go over the management tunnel.
- **Configs in the panel's own shape** (DNS 1.1.1.1, which Server 1 sends to AdGuard; no custom
  MTU), so they behave like the ones users already have.
- **The server's domain as `Endpoint`** in new configs: an IP change (new provider) needs a DNS
  update, not new configs. Existing configs are untouched.
- **One UDP range per server for user inbounds** (`firewall_user_udp_range: 20000-29999`): new
  users need no firewall change. Silent to anyone without a key.
- VLESS with a subscription stays an optional later addition.

## Consequences

- Adding or removing a person takes seconds and interrupts nobody.
- The bot is now powerful: it answers only the owner's chat id; the token cannot change panel
  settings or logins; rotate it with the command above if the bot host is ever compromised.
- A `.conf` (with the device's private key) passes through the owner's Telegram chat; that is how
  it would be handed over anyway.
- Proven on staging: every button; a generated config made a real WireGuard handshake and reached
  the internet. On the servers: the bot reads both panels (13 and 9 users).
- Existing users appear in the list and can be resent or managed; nothing about them changes
  unless a button is pressed.

## Extension 2026-12-02: operators

The owner shares user creation with a trusted person (an **operator**), without sharing deletion
or anyone else's users.

- **Joining by invite, not by ID:** the owner's `/invite` makes a one-time deep link
  (`t.me/<bot>?start=<code>`, 22 random characters, 24 hours). Opening it only creates a request;
  the owner's ✅ makes it an operator. A used, expired or unknown code gets no reply. A Telegram
  bot cannot be hidden from search, so the protection is that finding it gives nothing: strangers
  are never answered.
- **An operator** creates users and devices without limit, and sees, resends, disables and gets
  traffic stats only for **the users he created**. He cannot delete: 🏷 *Mark for deletion*
  disables the user at once and hides it from him; the owner gets ✅ Confirm delete / ↩️ Restore.
  Every operator action is reported to the owner.
- **Ownership and marks live in the panel**, in the inbound's remark (`Anna #op<chat id>`,
  `[del] Anna #op<chat id>`): they survive restarts and backups and show in the 3x-ui UI.
  Configs carry the name without the tags.
- **Every action is checked again against the panel**: inline-button data can be forged by a
  modified Telegram client, so hiding buttons is not the control.
- **Operators are data:** `operators.json` in the bot's state directory (in the nightly backup),
  managed with `/operators` (revoke). The owner's chat id stays in the vault.

Why not "all users" for operators: resending a config hands over the device's private key, so
seeing a user means being able to use it.

Tested: the role rules with a fake panel, forged buttons included
(`ansible/roles/reach_bot/tests/test_roles.py`); the panel API part on staging (3x-ui 3.11.0:
tagged remarks, mark and restore, per-device traffic).

Operation: [runbook 13](../runbooks/13-users-from-telegram.md).

## Amendment 2026-12-02: MTU 1280

Replaces "no custom MTU" in the Decision. A friend's phone on Server 2 loaded Telegram text but
no photos or videos; YouTube (QUIC, smaller packets) worked. With no MTU in the config the client
used 1420, so the outer packets reached 1500 bytes, and on a path with less room the big ones were
dropped silently. `MTU = 1280` in his config fixed it. New users now get `mtu: 1280` on their
inbound and `MTU = 1280` in the .conf (`WG_MTU` in `xui_users.py`); a config sent again for an
existing inbound carries that inbound's own MTU (1420 for the users moved from wg-easy, which
work), or 1280 if it has none. Cost: slightly more packets for the same data, too small to notice.

## Amendment 2026-12-03: VLESS links (phase A)

Replaces "VLESS with a subscription stays an optional later addition" in part: direct links now,
a subscription later. The owner chooses who gets VLESS; WireGuard stays the default.

- **One VLESS client per person and server**, on every user VLESS inbound of the server (Server 1:
  TCP 8443 and XHTTP 11139; Server 2: TCP 8443). One UUID, one traffic counter, one switch. The
  list of inbounds comes from Ansible (`xui_inbounds`: every `vless` kind except the relay).
- **Linked to the person by the client's comment** (`wg:<WireGuard inbound tag>`), so ownership and
  operators' rights follow the WireGuard inbound, which the bot already checks on every action.
- **It follows the person:** disable, mark, restore and delete act on the VLESS client too (VLESS
  first when deleting, so a failed second step leaves no orphan).
- **Vision on TCP links only.** The panel keeps `xtls-rprx-vision` on the TCP inbound and drops it
  on XHTTP by itself; XHTTP links carry no flow. Existing clients are not switched to Vision.
- **Same narrow token:** `/clients/add` (several `inboundIds`), `/clients/update/:email` and
  `/clients/del/:email` are in the `node-sync` scope (3x-ui 3.11.0 source); `/clients/get` and
  `/clients/links` are not, so the bot reads `/inbounds/list` and builds the links itself.
- **`subId` set on every client,** so the subscription (phase B, behind a reverse proxy) needs no
  re-issue.

Proven 2026-12-03 on the lab entry with the `node-sync` token and a real Xray client: TCP + Vision
and XHTTP answered; disable cut both within 3 s and enable restored them, live; delete removed the
client from both inbounds. Code tests: `tests/test_vless.py` (lifecycle against an in-memory
panel) and `tests/test_roles.py` (forged 🔗 buttons refused). On staging with a phone: link
imported and connected.

Found on the way: Server 2's WARP account had stopped carrying traffic (at least since 2026-11-28),
so its 8443 users had no IPv4 for about ten days; staging, restored from Server 2's database,
shared the same dead account. A new account in the panel and an Xray restart fixed both. The
error "no known endpoint for peer" seen on both servers belongs to an old WireGuard user inbound,
not to WARP: only a real-traffic test (the panel's **Real delay**, or a client through 8443 to an
IP address) shows WARP's state.
