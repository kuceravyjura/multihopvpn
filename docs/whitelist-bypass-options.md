# Mobile whitelist blocks: options (not built)

**Status:** written up 2026-12-01 as an option; **nothing here is built.** Nothing in this
repository depends on it.

Some countries switch mobile internet to a **whitelist** during regional shutdowns: everything is
blocked except approved services. Russia has done this since 2025, region by region, on mobile
networks only (wired internet and Wi-Fi are unaffected, according to the ministry). This page
collects what is known about getting through, and how each option would fit this repository.

The facts come from community sources (GitHub issues, forum threads, blog posts, one
October 2026 report), not official ones, and change month to month. Check the
[sources](#sources) before acting on them.

## Why the usual setup stops working

In whitelist mode a connection passes only if **its destination address is in an allowed range**,
and some operators also require **its TLS name (SNI) to be an allowed name**.

- Reality already disguises traffic well and presents an allowed name (the entry's default
  camouflage is `ya.ru`). That covers the name.
- It does not help with the address. An entry server at a small hosting provider is very likely
  outside every allowed range, so mobile users lose it as soon as their region switches to
  whitelist mode, whatever the protocol.

**So the fix is an entry address that is on the lists.** The exit server abroad is not affected:
traffic from a Russian datacenter to it is not under the mobile whitelist.

## The options

### A. Relay VM at a large Russian cloud (the strongest option)

A small VM at Yandex Cloud, VK Cloud or Selectel, with a static IP that falls in a whitelisted
range, used as a **second entry server**:

```
Mobile user in whitelist mode → relay VM (whitelisted address, Reality as ya.ru) ─┐
                                                                                   ├→ exit server → global internet
Everyone else, as today       → entry server (any hosting)                        ─┘
```

- **Protocol:** VLESS + XHTTP + Reality with a whitelisted name, the same as the entry today. The
  October 2026 report measured 26–94 Mbit/s from such a relay to an exit abroad.
- **Getting a good address:** reserve a static IP, check it against the community lists
  (e.g. [kort0881/russia-whitelist](https://github.com/kort0881/russia-whitelist) with its check
  script), and release it and try again if it doesn't match. Not every address of these
  providers is whitelisted, and taking whatever comes is called unreliable now.
- **Risk:** reportedly the authorities asked hosting providers and CDNs to move whitelisted
  services into separate subnets, to stop exactly this. An address that works can stop working.
- **Cost:** one small VM at a flat monthly price (one author runs a four-level setup for about
  265 ₽ a month); check current prices.

### B. XHTTP through a Russian CDN (a cheap fallback)

Your own domain served through Yandex Cloud CDN, VK Cloud CDN, EdgeCDN or similar, with the CDN
forwarding to the exit server (or the entry).

- **Why it can work:** large Russian sites use these CDNs' edges, so their addresses are likely
  whitelisted, and there's no address to hunt for.
- **Why it's less predictable:**
  - The operator sees **your** domain as the name, which is on no list; operators that also
    filter by name drop it.
  - XHTTP needs a CDN that passes streamed requests. Some CDNs disabled POST to stop Xray; one
    tester got through Yandex's CDN with XHTTP over PUT.
  - The October 2026 report rates it "works only if the CDN is whitelisted", with low-to-medium
    confidence.
- **Cost:** per gigabyte delivered, so a heavy user costs real money; nothing while idle.
- **Terms:** proxying VPN traffic may break the CDN's terms of service.
- **Cloudflare does not work:** it is not on the lists.

### C. WebRTC through domestic video-call services (an emergency last resort)

Tunnelling through the media servers of video-call services that stay reachable in whitelist mode.
Used in Iran since 2024.

- **Yandex Telemost:** closed in February–March 2026 (its TURN servers began refusing foreign
  addresses).
- **VK calls:** reported to work a little longer, but there are no solid 2026 measurements from
  Russia.
- **Speed and stability:** low; slow and fragile at best.

### Not enough on its own

- **Reality with a whitelisted name** (what this setup already does): needed, but not sufficient
  while the address isn't whitelisted.
- **QUIC / Hysteria:** QUIC is reportedly cut by name on any port. One user reported Hysteria
  working where Reality was blocked, which is a single report.

## At a glance

| | A. Relay VM | B. Russian CDN | C. WebRTC |
|---|---|---|---|
| Whitelisted address | maybe: check and retry | likely (shared edges) | yes (the service's own) |
| Name the operator sees | `ya.ru` via Reality (whitelisted) | your domain (not whitelisted) | the call service's |
| Protocol | VLESS + XHTTP + Reality, as today | XHTTP over the CDN (PUT); no Reality | custom tunnel |
| Speed | good (26–94 Mbit/s reported) | good if it passes | low |
| Cost | flat, small | per GB | none |
| How long it may last | until the subnet is moved | until the CDN closes it | Telemost already closed |
| Fit with this repository | a second entry server, same role | CDN setup outside Ansible, a domain | new code |

## How option A would fit this repository

- **Inventory:** the relay as a second host in group `xray_entry`. The code assumes one entry
  today, so a few places that take "the first entry host" (alert rules, the exit's AdGuard
  ClientID) would need to accept two.
- **Build:** the same `xui` / `xui_config` / `certs` roles build it, from zero like the lab.
- **Users:** a second profile in their app ("whitelist mode"). Some apps switch to it automatically
  when the first one fails.
- **Firewall:** the exit's relay inbound accepts the second entry too.

## Testing without being there

A real test needs a phone in a region in whitelist mode. Without one:

1. **Before anything:** check whether the entry's address is in the community lists. For this
   repository's entry server the answer is known: it isn't.
2. **Passive:** the panel records each client's last activity (ADR 0009). When a region switches to
   whitelist mode, users who keep connecting through the relay show it works, with no effort from
   them.
3. **One tap:** a user in whitelist mode switches to the second profile and sends a screenshot of
   any site opening.

## Sources

- [net4people #650: bypassing Russia's mobile whitelists](https://github.com/net4people/bbs/issues/650)
- [net4people #516: Russia mobile network whitelist](https://github.com/net4people/bbs/issues/516)
- [net4people #618: tunnelling through whitelisted WebRTC carriers](https://github.com/net4people/bbs/issues/618)
- [Best VPN Protocol & Deployment for Russia, October 2026 (gist)](https://gist.github.com/nothing-holding/b7f30332411dabbd151abe8184e591fd)
- [Xray-core PR #5414: XHTTP options against CDN detection](https://github.com/XTLS/Xray-core/pull/5414)
- [kort0881/russia-whitelist: whitelisted domains, address ranges, check script](https://github.com/kort0881/russia-whitelist)
- [trymyfear/Russia-whitelist-bypass: deployment guide](https://github.com/trymyfear/Russia-whitelist-bypass/blob/main/docs/DEPLOYMENT.md)
- [Habr: a VPN that survived the whitelists](https://habr.com/ru/articles/1021160/)
- [ntc.party: working whitelist bypass thread](https://ntc.party/t/%D1%80%D0%B0%D0%B1%D0%BE%D1%87%D0%B8%D0%B9-%D0%BE%D0%B1%D1%85%D0%BE%D0%B4-%D0%B1%D0%B5%D0%BB%D1%8B%D1%85-%D1%81%D0%BF%D0%B8%D1%81%D0%BA%D0%BE%D0%B2/21884?page=8)
