# Mobile whitelist blocks: options (not built)

**Status:** written up 2026-12-01 as an option; **nothing here is built.** Nothing in this
repository depends on it.

Some countries switch mobile internet to a **whitelist** during regional shutdowns: everything is
blocked except approved domestic services. Wired internet and Wi-Fi usually keep working. This
page describes what still gets through, and how each option would fit this repository.

Known case: Russia, region by region since 2025. The facts below come from community reports from
there (see [sources](#sources)), not official ones, and change month to month. Methods that have
already been closed are left out. Check the current state before acting on them.

## Why the usual setup stops working

In whitelist mode a connection passes only if **its destination address is in an allowed range**,
and some operators also require **its TLS name (SNI) to be an allowed name**.

- Reality already disguises traffic well and presents an allowed name: the entry's camouflage is a
  popular domestic site (ADR 0006). That covers the name.
- It does not help with the address. An entry server at a small hosting provider is very likely
  outside every allowed range, so mobile users lose it as soon as their region switches to
  whitelist mode, whatever the protocol.

**So the fix is an entry address that is on the lists.** The exit server abroad is not affected:
traffic from a domestic datacenter to it is not under the mobile whitelist.

## The options

### A. Relay VM at a large domestic cloud (the strongest option)

A small VM at one of the country's large cloud providers (the ones whose address ranges carry
approved services), with a static IP that falls in a whitelisted range, used as a **second entry
server**:

```
Mobile user in whitelist mode → relay VM (whitelisted address, Reality as a domestic site) ─┐
                                                                                            ├→ exit server → global internet
Everyone else, as today       → entry server (any hosting)                                 ─┘
```

- **Protocol:** VLESS + XHTTP + Reality with a whitelisted name, the same as the entry today. One
  report measured 26–94 Mbit/s from such a relay to an exit abroad.
- **Getting a good address:** reserve a static IP, check it against the community lists of
  whitelisted ranges, and release it and try again if it doesn't match. Not every address of these
  providers is whitelisted.
- **Risk:** the authorities can ask providers to move approved services into separate subnets,
  as reportedly happened in Russia, to stop exactly this. An address that works can stop working.
- **Cost:** one small VM at a flat monthly price.
- **Example (Russia):** Yandex Cloud, VK Cloud, Selectel.

### B. XHTTP through a domestic CDN (a cheap fallback)

Your own domain served through one of the country's CDNs, with the CDN forwarding to the exit
server (or the entry).

- **Why it can work:** large domestic sites use these CDNs' edges, so their addresses are likely
  whitelisted, and there's no address to hunt for.
- **Why it's less predictable:**
  - The operator sees **your** domain as the name, which is on no list; operators that also
    filter by name drop it.
  - XHTTP needs a CDN that passes streamed requests. Some CDNs disable POST to stop Xray; XHTTP
    over PUT has been reported to get through.
  - It works only where the CDN's edges are whitelisted (low-to-medium confidence in reports).
- **Cost:** per gigabyte delivered, so a heavy user costs real money; nothing while idle.
- **Terms:** proxying VPN traffic may break the CDN's terms of service.
- **International CDNs** (such as Cloudflare) are usually not on a country's whitelist.
- **Example (Russia):** Yandex Cloud CDN, VK Cloud CDN, EdgeCDN.

## At a glance

| | A. Relay VM | B. Domestic CDN |
|---|---|---|
| Whitelisted address | maybe: check and retry | likely (shared edges) |
| Name the operator sees | a domestic site via Reality (whitelisted) | your domain (not whitelisted) |
| Protocol | VLESS + XHTTP + Reality, as today | XHTTP over the CDN (PUT); no Reality |
| Speed | good | good if it passes |
| Cost | flat, small | per GB |
| How long it may last | until approved services move subnets | until the CDN closes it |
| Fit with this repository | a second entry server, same role | CDN setup outside Ansible, a domain |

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

1. **Before anything:** check whether the entry's address is in the community lists of
   whitelisted ranges. For this repository's entry server the answer is known: it isn't.
2. **Passive:** the panel records each client's last activity (ADR 0009). When a region switches to
   whitelist mode, users who keep connecting through the relay show it works, with no effort from
   them.
3. **One tap:** a user in whitelist mode switches to the second profile and sends a screenshot of
   any site opening.

## Sources

Russia, 2025–2026:
- [net4people #650: bypassing Russia's mobile whitelists](https://github.com/net4people/bbs/issues/650)
- [net4people #516: Russia mobile network whitelist](https://github.com/net4people/bbs/issues/516)
- [Best VPN Protocol & Deployment for Russia, October 2026 (gist)](https://gist.github.com/nothing-holding/b7f30332411dabbd151abe8184e591fd)
- [Xray-core PR #5414: XHTTP options against CDN detection](https://github.com/XTLS/Xray-core/pull/5414)
- [kort0881/russia-whitelist: whitelisted domains, address ranges, check script](https://github.com/kort0881/russia-whitelist)
- [trymyfear/Russia-whitelist-bypass: deployment guide](https://github.com/trymyfear/Russia-whitelist-bypass/blob/main/docs/DEPLOYMENT.md)
- [Habr: a VPN that survived the whitelists](https://habr.com/ru/articles/1021160/)
