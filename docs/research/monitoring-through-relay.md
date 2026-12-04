# Research: Server 1's monitoring and management through the relay (roadmap 4.7)

Status: **built and live 2026-12-04** (lab first: `vm-entry` = Server 1, `vm-exit` = Server 3). See
"What the lab showed" at the end; the open questions below are answered there.

## Goal

Since 2026-12-04 nothing crosses the Russian border except the VLESS relay (ADR 0001 and 0005
amendments). Server 2 (monitoring, bot) still has to reach Server 1's local services:

| Service on Server 1 | Port | Used by |
|---|---|---|
| node exporter | 9100 | Prometheus |
| blackbox exporter (relay probe) | 9115 | Prometheus |
| reach agent | 9116 | Prometheus |
| xui exporter | 9117 | Prometheus |
| 3x-ui panel API | 6902 | the bot (users), Ansible later |

Rule: **Server 1 only opens outgoing connections**, and only the relay to the exit.

## Path

```
Server 2 ──wg-mgmt (both abroad)──▶ Server 3 :91xx ──inside the relay (VLESS reverse)──▶ Server 1 127.0.0.1:<port>
```

Server 3 is already the relay's exit; Server 2 ↔ Server 3 has a wg-mgmt peer since 2026-12-04.

## What Xray offers (docs read 2026-12-04, Xray on Server 1 and 3: 26.10.21)

- **The classic reverse proxy (top-level `reverse` with `bridges` / `portals`) is gone:** the docs
  page is now "Legacy Reverse Proxy", and the old block "causes a configuration loading error".
  Not an option.
- **VLESS reverse proxy** is the current form:
  - *Portal side* (Server 3, the relay inbound): a VLESS user gets `"reverse": {"tag": "<outbound tag>"}`.
    That user's connections then carry a reverse tunnel **and can no longer be used as a normal
    forward proxy**. So it must be a **second user** on the relay inbound, not the relay's own.
    Traffic routed on Server 3 to that outbound tag goes back into Server 1.
  - *Bridge side* (Server 1): a VLESS outbound with `"reverse": {"tag": "<inbound tag>"}` dials
    Server 3 by itself and registers the tunnel. On Server 1, route that inbound tag to `freedom`
    outbounds that redirect to `127.0.0.1:<port>`.
  - With several connections registered, Xray picks one at random per request.

## Design sketch

- **Server 3:** one `tunnel` inbound per Server 1 service, listening on wg-mgmt only
  (`10.99.0.13:9100`, `:9115`, …), each with a fixed rewrite to a **distinct internal address**
  (for example `127.0.0.1:9100`). All of them are routed to the reverse outbound tag.
- **Server 1:** traffic arriving on the reverse inbound goes to `freedom` with the destination
  kept (sniffing off), and a routing rule allows only `127.0.0.1` and those ports, nothing else.
  That allow-list is the security boundary: the reverse tunnel must not become a way into
  anything on Server 1 except these services.
- **Server 2:** Prometheus targets for `s1-msk` change from `10.99.0.11:<port>` to
  `10.99.0.13:<port>`, with `host: s1-msk` labels kept, so dashboards and alerts don't change. The
  bot's Server 1 panel URL changes the same way.
- **Transport:** the reverse outbound uses the same address, port and REALITY/XHTTP settings as
  the relay outbound. On the wire it is one more VLESS connection from Server 1 to Server 3:1111,
  indistinguishable from the relay.

## Open questions for the lab

1. Does 3x-ui keep a `reverse` field on a client in the inbound's settings, or does the panel
   drop unknown fields? If dropped: put the reverse user in the Xray template part that the panel
   passes through (as with `observatory`), or keep it in xui_config's template.
2. Can the destination port be carried through the tunnel (one tunnel, many ports), or does each
   port need its own rewrite on Server 3? (Docs: not stated.)
3. Mux: the legacy docs said not to enable mux on top; the VLESS docs say nothing. Test with the
   relay's xmux settings.
4. Memory on Server 1 (512 MB): no new process; one more outbound in the existing Xray. Measure.
5. If the relay to Server 3 is down, Server 1 falls back to direct (zapret) for users. The reverse
   tunnel must **not** fall back: it must be pinned to Server 3, never the balancer.

## Second door (roadmap 4.6, later)

The same tunnel could also carry SSH (port 22) and the panel's web UI, so the owner reaches
Server 1 even if wg-mgmt from the PC gets filtered. Two doors: wg-mgmt from the PC (first) and
the relay through Server 3 (second).

## What the lab showed (2026-12-04)

1. **3x-ui keeps the `reverse` field** on a client (added with `/panel/api/clients/add`); Xray sees
   it after the next restart, so `xui_apply.py` restarts Xray after adding one. The panel wants
   `tgId` as a number.
2. **One tunnel, many ports:** the destination travels with each request, so the exit has one
   `tunnel` inbound per port (port + 10000) and all of them go into the same tunnel.
3. **Mux:** works with the relay's own XHTTP + xmux settings unchanged.
4. **Freedom blocks every target of reverse-tunnel traffic by default** ("blocked target …
   blackholing"); `finalRules` must allow the entry's own address and ports. That is the second
   lock next to the routing rule; a port not listed (SSH, 22) stayed closed in the test.
5. **Xray refuses duplicate `ruleTag`s** (the whole config fails to load): each rule gets its own.
6. **The target is the entry's wg-mgmt address,** not 127.0.0.1: the exporters listen there.
7. **Boot order:** Xray on the exit listens on wg-mgmt, so x-ui gets `After=wg-quick@wg-mgmt`
   (drop-in `20-after-wg-mgmt.conf`); the panel also retries a failed Xray every 2 s.
8. A variable that uses `hostvars` cannot itself be read through `hostvars` from another host:
   `mgmt_reach_host` holds a host name, and each consumer looks up its wg-mgmt address.
