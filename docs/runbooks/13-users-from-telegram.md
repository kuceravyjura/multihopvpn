# Runbook 13: users from Telegram

Why and how: [ADR 0010](../adr/0010-users-from-telegram.md).

## Everyday

In the bot: `/menu`.

| Button | What happens |
|---|---|
| ➕ New user | name → server → a new WireGuard inbound for that person; you get `Name-dev1.conf` + QR |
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

## VLESS links (for users whose VLESS app works)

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
only; per user 📱 Add device · 🔁 Send config · 🔗 VLESS · ⏸ / ▶️ · 🏷 Mark for deletion. You get a message
for each of his actions. A marked user is disabled at once; you answer the message (or open it in
👥 Users) with ✅ Confirm delete or ↩️ Restore.

In the 3x-ui panel, his users show as `Name #op<his chat id>`, marked ones as `[del] Name #op…`.
Keep those tags when you edit a remark by hand, or the bot stops treating the user as his.

Revoking an operator keeps his users (they are yours from then on, still tagged). A leaked invite
link is harmless once used or expired, and an unexpected request is simply ❌.

## Setup (done 2026-11-24)

1. Tokens, one per server, scope `node-sync`, straight into the vault:
   `/usr/local/x-ui/x-ui setting -getApiToken -tokenName homelab-bot -tokenScope node-sync` (on the
   server, as root; the full path: on some installs `x-ui` alone is the menu script) → `vault_xui_token_s1`, `vault_xui_token_s2`. Plus `vault_s1_domain`.
2. `firewall_user_udp_range: "20000-29999"` in both servers' host_vars;
   `ansible-playbook site.yml -l s1-msk --tags firewall`, same for `s2-lt` (disarm after).
3. `ansible-playbook site.yml -l s2-lt --tags reach_bot`: installs `qrencode`, the modules, and
   reads each panel's port and secret path from its database at deploy time.

## Rotate a token

On the server: the same `-getApiToken -tokenName homelab-bot` command prints a new token and
invalidates the old one. Put it in the vault, re-run the `reach_bot` tag.

## Undo

- Remove the panels from the bot: delete `vault_xui_token_s1/_s2`, re-run `--tags reach_bot`.
- Revoke the tokens in each panel (Settings → API tokens) or rotate them.
- `firewall_user_udp_range: ""` and re-run `--tags firewall` (users created in the range would
  stop connecting).
