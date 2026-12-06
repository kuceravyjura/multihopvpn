# ADR 0015: one subscription link per person (roadmap 2.2)

**Status:** proposed. 2026-12-04: options written. 2026-12-05: the owner's direction is **inside
the tunnel** (option B) behind **our own front with a swappable backend** (3x-ui today, Remnawave
later). 2026-12-06: code written (lab only, below); accepted after the lab test and a phone test. Follows ADR 0010 and its VLESS
amendment (phase A) and ADR 0014 (fleet).

## Context

Today the bot gives each VLESS person direct `vless://` links + QR codes, one per inbound (Server 1:
TCP 8443 and XHTTP 11139). When an inbound changes (keys, camouflage name, port, a new server),
every person must re-import by hand. Server 2's filtering (2026-12-03) showed how often that can
happen. A **subscription** is one URL; the app re-reads it every few hours and picks up changes.

What 3x-ui 3.11.0 already has (checked in its source and docs, tag `v3.11.0`):

- A **separate subscription server** (default port 2096, own path, optional TLS). URL:
  `<host>:<subPort>/<subPath>/<subId>`. It lists **every enabled client with the same `subId`**
  across the panel's inbounds (VLESS, WireGuard as `wireguard://`, others). Formats: base64 links,
  Xray JSON, Clash/Mihomo. Headers with traffic and expiry, which apps show.
- **External links per client** (a fixed link, or another subscription merged in). Set through
  `/clients/:email/externalLinks`, which is **not** in the bot's narrow `node-sync` token scope.

What Remnawave has (lab, ADR 0014): a subscription page per user, addressed by the user's
`shortUuid` (`rw_apply.py` reads it); the lab's client test imports from it.

What we have:

- Since phase A the bot sets one random `subId` per person's VLESS client, and the same client sits
  on both of Server 1's VLESS inbounds. So **Server 1's built-in subscription already lists each
  person's profiles**; only the way in is missing (2096 is open on wg-mgmt only).
- WireGuard devices made by the bot have **no `subId`**, so they are in no subscription. That is
  right: the official WireGuard app reads `.conf`/QR, not subscriptions.
- Server 1 (Moscow) is the only server reachable from Russia. Server 2 is filtered from Russia.
  Server 3 stays hidden.

## Options considered: how does a phone in Russia fetch the list?

| | Option | Good | Bad |
|---|---|---|---|
| A | Public on Server 1 (HTTPS, IP certificate) | Simple; first import without a VPN | New public signal on the entry: periodic fetches from many phones (a beacon), a rare Let's Encrypt IP certificate, a 3x-ui-shaped server for probers |
| **B** | **Only inside the tunnel:** the app fetches through its own VLESS profile; Server 1's Xray answers that address itself | Nothing new on the internet; fetches look like ordinary VPN traffic | First import needs the direct link (the bot sends it); works only in apps that update subscriptions through the proxy (lab test) |
| C | Server 2's domain | Real certificate | Only for people abroad |

**Direction: B.** It follows "between Russia and abroad, only the VLESS relay" and adds no beacon.

## Design (draft)

### 1. The link is ours, the backend is swappable

The URL a person keeps is the long-lived contract: it must outlive the backend. So the bot never
hands out a raw 3x-ui or Remnawave URL. It hands out **our** URL; a thin front forwards it:

```
app (through its VLESS profile)
  └─► http://<sub address>/<secret path>/<token>
        front (nginx, on Server 1, reachable only through the tunnel)
          ├─► 3x-ui sub server, 127.0.0.1:<subPort>/<subPath>/<subId>     today
          └─► Remnawave subscription page /<shortUuid>                     later
```

- **Common format = the base64 link list.** Both backends return it; apps cannot tell them apart.
  Extras (Clash/sing-box templates, per-app formats by User-Agent) differ and are not part of the
  contract.
- **Token:** today the token *is* the person's 3x-ui `subId`, so no mapping file and no new
  write channel from the bot to Server 1. When a person moves to Remnawave, a mapping
  `token → shortUuid` (from code or the migration script) sends them there. The app notices nothing.
- **Later, merging:** the front can join several sources into one list (e.g. Server 2's backup
  profiles) without the wider 3x-ui token.

### 2. Inside the tunnel

- Server 1's Xray gets a routing rule: the sub address → a local `freedom` outbound to the front.
  Nothing listens on a public address; the firewall does not change.
- **The sub address**, two candidates, chosen by the lab test:
  - a **name** under the reserved private top-level domain `.internal` (the hostname stays the same
    if the front moves; Xray routes by name when the app sends the name to the proxy);
  - a **private IP address** (works even if the app resolves names itself; tied to where the
    front is).
- **Plain HTTP inside the tunnel** is fine: the VLESS + REALITY tunnel already encrypts it. If an
  app refuses `http://`, the lab test shows it.
- With the VPN off, the app's fetch simply fails (private address), and it keeps the last list.

### 3. The bot

Shows, per VLESS person: the direct links + QR (to get started), then the subscription URL + QR and
one line: "turn on *update through proxy* in the app". A new button "🔄 new subscription link"
regenerates the `subId` (cuts a leaked link). Operators see only their own people (same check as
phase A).

### 4. Panel and front from code (branch `subscriptions`)

Variables in `group_vars/all/subscriptions.yml`, switched on per entry server (`sub_enabled`).

- **`xui_config` → `subscription.yml`:** 3x-ui's subscription server on `127.0.0.1:2096`, plain
  HTTP, path `/xs/`, refresh 12 h, base64 on, built-in page off (`subProfileMode: none`: it shows
  every config), JSON/Clash off. 3x-ui 3.11 has no CLI flag or token-scoped API for these, so they
  are written to the panel database **with the panel stopped** (the 2026-12-01 lesson in the
  `certs` role), only when something differs. Stopping the panel stops Xray: a few seconds' drop
  for users, once.
- **`sub_front` role:** nginx on `127.0.0.1:2097`. `/s/<token>` (8–64 safe characters) goes to the
  token's backend, GET/HEAD only; everything else gets 404; no access log (the URL is the secret).
  Installed with Debian's `policy-rc.d` held, so the stock site never answers on port 80 (open on
  Server 1 for certificate renewal).
- **The server address in the links:** 3x-ui writes the request's `Host` into the links it lists
  (when the inbound has no public listen address and the panel no domain setting). The front sets
  it to `sub_link_host`, which must match the address the bot's direct links use.
- **`xray-entry.json.j2`:** `sub-front` = `freedom` with `redirect` to the front and `finalRules`
  allowing only that; routing rules for `sub_address` (default `10.211.7.10`) and `sub_names`,
  right after the management rules, before everything else.
- **Bot:** `sub_url` per panel (from the inventory); the subscription link + QR after the direct
  links; "🔄 New subscription link" = a new `subId` on both inbounds (`/clients/update`, in the
  bot's `node-sync` scope). Tests: `test_vless.py`, `test_roles.py` (a forged button is refused).
- **Lab:** on `vm-entry`; the test user's `sub.txt`; `lab-client-test.sh` checks the link through the
  tunnel, a malformed token (404 from the front), and no answer outside the tunnel.
- Later: a probe on Server 2 fetching one test subscription through the reverse tunnel.

**Lab, 2026-12-06** ([run 47698065464](https://github.com/kuceravyjura/multihopvpn/actions/runs/47698065464),
`home`, fresh VMs, 8 min 25 s): build from zero and the second run passed (the second run changed
only SSH hardening, so the settings are written once); the client test passed, including:
subscription through the tunnel lists the test user's link; a malformed token gets the front's 404;
outside the tunnel the address does not answer. Checked by hand on `vm-entry`: the links carry
`sub_link_host` (the server's public address), not the loopback address the request came to;
`/clients/update` with a new `subId` cuts the old link at once and the new one lists the profile.

Still open: a phone test with real apps (update through the proxy; the address vs the
`.internal` name); production (Server 1: `sub_link_host` = the bot's endpoint domain).

## Lab test (decides the open points)

On vm-entry, with a real phone:

1. **Choose the recommended app(s).** No app is chosen yet: most people use the WireGuard app on
   phones, with per-app split tunneling that leaves Russian apps outside the VPN. A VLESS app must
   keep that habit. Candidates: v2rayNG, Hiddify, Happ (Android); one for iOS. For each, check:
   - **per-app split tunneling** (Android; iOS allows no per-app VPN for normal apps at all);
   - **no open local proxy port** that other apps on the phone could use to find the server's
     address (Xray-based apps often run a local SOCKS/HTTP port; the WireGuard app has none);
   - VLESS + REALITY over TCP with Vision **and** over XHTTP;
   - updates a subscription **through its own profile**, with a `.internal` name, a private IP,
     or both; accepts `http://`.
2. Traffic headers pass through the front (the app shows used traffic).
3. The same token served first by 3x-ui, then by Remnawave (lab fleet), with no re-import.
4. Undo: `subEnable: false` and the front off; the direct links keep working throughout.

Then staging → Server 1.

## Open questions for the owner

- No app chosen yet (2026-12-05): the lab test above picks one. Subscriptions help only VLESS
  users; WireGuard people (most of them today) keep `.conf` + QR. Their app is **WG Tunnel**
  (Android, open source, v5.10.1 on 2026-12-04): WireGuard and AmneziaWG only, no VLESS, no
  subscriptions; per-app split tunneling; an optional local SOCKS5/HTTP proxy mode (must stay off,
  see the local-port check above). So VLESS people need a second app anyway.
- Server 2's backup profiles in the same list later (through the front's merge)?
