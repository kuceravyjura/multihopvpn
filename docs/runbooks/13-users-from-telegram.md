# Runbook 13: users from Telegram

Why and how: [ADR 0010](../adr/0010-users-from-telegram.md).

## Everyday

In the bot: `/menu`.

| Button | What happens |
|---|---|
| New client | Enter a name and choose Server 1 (WireGuard config and QR) or, when enabled, Server 3 (VLESS link and QR). Server 2 serves existing clients only. |
| 👥 Users | everyone with traffic and number of devices; tap a person |
| 📱 Add device | one more client in that person's inbound; you get its `.conf` + QR |
| 🔁 Send config | resend a device's config (asks which device if there are several) |
| 🔗 VLESS | first press: the person's VLESS client on the server; every press: its links + QR codes (see below) |
| ⏸ / ▶️ | disable or enable the person (all devices) |
| 🗑 Delete | removes the person's inbound and every device; asks first |

Hand-over: PC users import the `.conf` in WireSock or WireGuard; phones scan the QR in the
WireGuard app (+ → Scan from QR code).

Nothing restarts: 3x-ui applies these changes live. Tested on staging (2026-11-24): adding and
removing a device rewrites only that person's inbound; Xray's process stayed the same throughout.

## VLESS links for WireGuard users

🔗 VLESS gives the person one VLESS client on every user VLESS inbound of that server, sent as
direct `vless://` links + QR codes: Server 1 gets two (**TCP**: Reality + Vision; **XHTTP**:
Reality), Server 2 one (**TCP**). Apps: v2rayNG, Hiddify, Happ, Streisand (+ → import from
clipboard, or scan the QR). Tell them: TCP first, XHTTP when TCP does not connect.

- It follows the person: ⏸ / ▶️, 🏷 mark, ↩️ restore and 🗑 delete act on it too.
- In the panel it is a client named `<name>-xxxx-vless` with the comment `wg:<the person's inbound
  tag>`; that comment links it to the person. Do not edit it by hand.
- Which inbounds count: every `vless` inbound of the server in Ansible except the relay
  (`xui_inbounds`). A new one there shows up in the bot by itself.
- Server 2's TCP inbound leaves through WARP: if VLESS users there "connect but nothing opens",
  check WARP first (panel → Outbounds → **Real delay** → Test all; the TCP test proves nothing).
- On Server 1 the bot sends a subscription QR after the direct links. Connect with a direct VLESS
  profile first, then add the subscription in the same app and refresh through the tunnel.
  Happ on Android passed the production pilot.
- Keep a direct profile available for recovery. To invalidate a leaked subscription URL, use
  **New subscription link** on the bot's subscription message and import the replacement URL.

## Operators (someone else creates users)

Who an operator is and why: [ADR 0010](../adr/0010-users-from-telegram.md#extension-2026-12-02-operators).

| You send | What happens |
|---|---|
| `/invite` | a one-time link, valid 24 h; send it to the person |
| (they open it) | you get "🔔 … asks for operator access" with ✅ Approve / ❌ Reject |
| `/operators` | operators (🚫 Revoke) and waiting requests (✅ / ❌) |

What the operator gets after `/menu`: ➕ New user · 👥 My users · 📊 Stats, for **his** users
only, including profiles assigned by the owner; per user 📱 Add device · 🔁 Send config · 🔗 VLESS · ⏸ / ▶️ · 🏷 Mark for deletion. You get a message
for each of his actions. A marked user is disabled at once; you answer the message (or open it in
👥 Users) with ✅ Confirm delete or ↩️ Restore.

In the 3x-ui panel, his users show as `Name #op<his chat id>`, marked ones as `[del] Name #op…`.
Keep those tags when you edit a remark by hand, or the bot stops treating the user as his.

To transfer an existing profile, the owner opens **Клиенты → profile → Назначить администратора**.
Check the server and recipient, then confirm within two minutes. Choose **Владелец** to take
the profile back. A WireGuard profile includes its devices and linked VLESS subscription.
A standalone VLESS transfer covers just that client. The previous operator loses access through
the bot, but copies of credentials remain usable. Rotate them separately if required.
If confirmation times out, reopen the profile and check the assignment before retrying.

Revoking an operator keeps his users (they are yours from then on, still tagged). A leaked invite
link is harmless once used or expired, and an unexpected request is simply ❌.

## Panel credentials

Use one 3x-ui token per panel, scope `node-sync`. Run
`/usr/local/x-ui/x-ui setting -getApiToken -tokenName homelab-bot -tokenScope node-sync`
on the intended host only. Reusing a token name invalidates its previous value. Store the
result privately in the encrypted vault under `vault_xui_token_s1`, `vault_xui_token_s2`
or `vault_xui_token_s3`. Retain the Server 2 token for managing existing profiles.
Coordinate rotations with the guarded bot rollout. A rollback cannot revive a revoked token.

## Direct profiles on Server 3

The bot adds a client to the existing TCP/REALITY inbound on 8443. It uses no WireGuard
port on this host. Sharing the direct endpoint reveals the relay exit to the recipient
and observers on the client network. Filtering that address can also disrupt Server 1.

Keep the three switches in `host_vars/s3-nl.yml` off until the corresponding step is approved.
Record approved values in inventory so a later run keeps them. The ordinary site workflow
skips the firewall and the bot. Never use a full site run to enable these profiles.

1. Check the backup and console access. Verify the existing listener, DNS and relay traffic.
   Issue a dedicated 3x-ui token with scope `node-sync` on Server 3. Store it as
   `vault_xui_token_s3` in the encrypted vault. Keep token output out of logs.
2. Set `s3_direct_public` to true. From the Ansible directory preview
   `ansible-playbook site.yml -l s3-nl --tags firewall --check --diff`. Inspect the diff
   privately. The only new public port should be TCP 8443. Apply the same command without
   the preview flags after approval. Check the rollback timer and reconnect over management SSH.
3. While the timer is armed, use a temporary test client on the existing inbound from an
   external network. Verify actual data transfer, DNS, expected egress and the Server 1
   relay probe. Remove only the test client. Confirm with `sudo homelab-fw-disarm` on
   Server 3 after checks pass. On failure use `sudo homelab-fw-transaction restore`
   or let the timer restore the previous rules. Verify management, relay and port closure.
4. Enable `reach_bot_direct_panel_enabled` and, only after the external test passes,
   `reach_bot_s3_accept_new`. Use the guarded GitHub Actions **bot** operation on Server 3.
   Verify one poller, existing clients, operator permissions, and new profiles on Servers 1
   and 3 only. Run **confirm-bot** with the same release ID within 15 minutes on success.
   Otherwise let the bot revert and check the previous service and operator state.

To pause enrollment, disable only `reach_bot_s3_accept_new` and redeploy the guarded bot.
Keep the listener and token while clients depend on them. Bot rollback does not undo firewall
changes or delete accounts. Reconcile inventory after rollback before the next run.
