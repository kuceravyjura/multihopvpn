# ADR 0015: Per-user VLESS subscriptions over the tunnel

**Status:** accepted. The Server 1 production pilot passed on 2026-12-08 with Happ on Android.
Compatibility with other clients and backend migration remain open.

Related decisions: [ADR 0010](0010-users-from-telegram.md) covers bot-managed users and direct
VLESS profiles, and [ADR 0014](0014-fleet.md) covers the Remnawave fleet.

## Context

The Telegram bot distributes one direct VLESS profile per inbound as a link and QR code. Changes
to an entry address, port, or key require users to re-import the affected profiles. A subscription
lets compatible clients refresh the profile list automatically.

3x-ui 3.11.0 has a separate subscription listener. It lists enabled clients that share a
`subId`, supports a base64 list of links as well as other formats, and supplies traffic and
expiry headers. The bot already assigns a shared `subId` to a person's VLESS client across
inbounds. WireGuard profiles continue to use configuration files and QR codes independently of
the subscription. Remnawave provides a subscription per user, addressed by `shortUuid`.

### Options considered

| Option | Benefit | Trade-off |
|---|---|---|
| Public HTTPS endpoint on the entry server | Clients can add a subscription before connecting | Adds a public listener and exposes periodic refresh traffic to outside observers |
| Endpoint reachable through the VLESS tunnel | Keeps refresh traffic inside the existing encrypted connection and adds no public listener | Requires a direct profile for initial connection and a client that can refresh through its proxy |
| Public endpoint on Server 2 | Uses an existing public domain and certificate | The filtering observed in December 2026 made Server 2 unsuitable as the sole endpoint for the affected users |

## Decision

Serve one subscription URL per VLESS user through the existing tunnel. Keep that URL stable when
moving a user between backends. The response contract is a base64 list of links.

```text
VLESS client -> Xray subscription route -> nginx on 127.0.0.1:2097
                                      -> 3x-ui backend on 127.0.0.1:2096
```

- **Routing.** The Xray entry template matches the configured `sub_address` or a name in
  `sub_names`. A `freedom` outbound with a fixed redirect sends requests to nginx. The client
  uses HTTP inside the encrypted VLESS tunnel. The front adds no public listener or firewall
  opening. The lab uses a private-address destination for the CLI test and `sub.lab.alt` for
  the Android test. The bot advertises the first configured name, falling back to the private
  address when the list is empty. Keep the advertised name stable after clients import it.
- **HTTP front.** nginx accepts GET and HEAD on `/s/<token>` for tokens of 8–64 URL-safe
  characters and returns 404 for other paths. It disables access logging because the URL contains
  a credential. It sets the backend's `Host` header to `sub_link_host` so 3x-ui advertises the
  same endpoint as the bot's direct profiles. The nginx installation leaves port 80 available
  for certificate renewal.
- **Backend handoff.** The token is the user's 3x-ui `subId`. A migration can map that existing
  token to the user's Remnawave subscription without changing the URL on the device. Joining
  profiles from several backends, including a backup entry, remains future work.
  The current design keeps the bot's scoped API access. 3x-ui's external-links API would require
  a broader token scope.
- **Bot behavior.** The bot provides the direct profiles first, then the subscription URL and
  QR code with instructions for refreshing through the proxy. Token rotation uses the existing
  scoped client API and invalidates the previous URL. Operators retain access to their own users.

### Production ownership

Operators control whether Ansible may apply subscription settings. With `sub_manage_panel: true`
on an existing entry, Ansible uses the on-host build credential and the loopback 3x-ui settings
API. The API accepts a full settings document. Ansible reads the current document, changes the
subscription keys, and verifies the result before restarting 3x-ui. User and inbound records
remain owned by the panel.

With the default `sub_manage_panel: false`, the operator sets these values in the panel.
Ansible verifies the saved settings and live binding before applying nginx or the Xray route.
Check mode previews a managed settings change without sending a save request or restarting
the service.

| Panel setting | Required value |
|---|---|
| Subscription listener | Enabled on `127.0.0.1:2096` |
| Backend path | `/xs/` |
| Domain override and TLS files | Empty |
| Refresh interval and output | 12 hours and base64 links |
| Profile page, JSON, and Clash output | Disabled |

Enable the infrastructure per entry server with `sub_enabled`. The disposable lab test fixture
seeds panel settings only on lab hosts configured for a test user and outside the production
VPS group. Panel changes that restart 3x-ui can interrupt existing WireGuard and VLESS
connections. Before the restart, verify the off-host backup and compare enabled local inbounds
in the panel with the generated Xray configuration.

## Consequences

Users need a working direct VLESS profile and an app that can refresh HTTP subscriptions through
its own proxy. If the entry address becomes unreachable, the client cannot fetch a replacement
through that entry. The recovery path is a new direct profile from the bot over an independent
connection. A multi-entry profile list can provide another path while at least one entry
remains reachable.

For planned inbound changes, add the replacement alongside the working inbound. Keep both
available for at least one refresh interval and confirm profile adoption before removing the
old inbound. Offline devices may require a longer overlap.

Routine rollback restores the previous Xray routes and removes the nginx front configuration.
Operators revert panel settings through 3x-ui. Reserve a database restore for recovery, since
an older snapshot can overwrite intervening user changes.

## Verification

| Scope | Result |
|---|---|
| Fresh home lab, 2026-12-06 | The build step took 6 min 52 s. A second run changed only SSH hardening. The client test found the expected profile through the tunnel, received HTTP 404 for a malformed token, and got no response outside the tunnel. [Lab run](https://github.com/kuceravyjura/multihopvpn/actions/runs/47698065464) |
| Manual lab checks | The profiles advertised the configured endpoint. Rotating the test client's `subId` invalidated the previous URL and the new URL returned the profile. |
| Android lab, 2026-12-07 | Happ imported the direct profile and refreshed the subscription at `sub.lab.alt`. v2rayNG imported the direct profile but subscription refresh failed on the first attempt. The cause remains undetermined. |
| Subscription deployment preflight | Preview accepted matching panel settings. A deliberate mismatch stopped before nginx with zero changes. A live lab client rerun passed the inside-tunnel, malformed-token, and outside-tunnel checks. |
| Lab rollback | Removing the subscription route and nginx front preserved WireGuard and direct VLESS. Reapplying both restored the subscription and passed the client test. |
| Server 1 pilot, 2026-12-08 | A real client refreshed over TCP and XHTTP, received both profiles, and got HTTP 404 for a malformed token. The same URL was unreachable outside the tunnel. The bot delivered the subscription QR and Happ imported both profiles. An existing WireGuard profile worked after rollout. All 20 enabled panel inbounds remained in live Xray, and nginx left port 80 available for ACME. |

### Remaining validation

- Retest v2rayNG with a working direct profile and HTTP subscription addresses allowed. Record
  the tested app and Android versions. Verify per-app routing before expanding client support.
- Keep LAN sharing disabled. For each enabled local SOCKS or HTTP proxy, verify on the device that
  an excluded app without valid credentials cannot relay traffic and that refresh still works.
- Verify traffic headers in the client and rehearse a backend transition with the same URL.
