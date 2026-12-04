# Inventory snapshots

## Background

These two servers are my own, built by hand and grown step by step since 2020. It started with
wg-easy, to play online games, and became my learning ground for Docker, Portainer and
WireGuard. From there I fixed one problem after another as I ran into it, reaching the global
internet among them, and the setup grew into a VPN and then a two-hop chain.

The two hops came first for a practical reason, before the large wave of Russian blocks
(Telegram, WhatsApp and others). Every change on a server could break the clients of family and
friends, and touching their devices again was the expensive part: VLESS was new, slower at the
time, and I did not know about subscriptions yet. So everyone got a one-time setup pointing at
Server 1, which I then left alone; all my changes went to the route from Server 1 to the exit
behind it. I tried several exit providers (some were slow, some raised prices); each switch was
a few seconds of lag for the family and no work on their devices. When the blocks of Telegram and
its MTProto proxies came, this setup needed nothing from me.

Routing is split in layers, and most of it moved from the devices to the server for the same
reason. Asking people to switch the VPN off for ordinary sites did not work, and split-routing
profiles by address differed between PC and phone clients and needed editing on every device
after each new block. What stayed on the devices is the part that never changes: a per-app
split. On phones only YouTube, Telegram, WhatsApp and a few apps people asked for use the
tunnel; on PCs Telegram, WhatsApp and one browser that I told them "opens anything" (it simply
sends everything to the tunnel). Inside the tunnel, Server 1 decides per connection what goes
abroad and what stays domestic. For a while a third split ran on Server 2: traffic for a service
that was unavailable from Lithuania went out through Cloudflare WARP and Psiphon, with the exit
country chosen. One more rule came from experience: Server 1 has a 100 Mbit/s port and 10 TB a month shared by everyone, and a
single user downloading torrents through it took the whole port and made the VPN unusable for
everyone else. BitTorrent has been blocked on the server since then.

The split itself works the other way round from most setup guides. They send everything abroad
except domestic sites (a deny-list of `geosite:ru`); here everything stays domestic except what
is listed to go abroad (an allow-list). Far less traffic crosses the border, so the relay and the
exit carry only what needs them, and I believe a smaller cross-border stream also draws less
attention from automatic detection. The cost is upkeep: a newly blocked site must be added.
That used to be by hand; since November 2026 Russia's block list is relayed automatically and a
checker reports sites still missing ([ADR 0008](../adr/0008-relay-by-block-list.md),
[ADR 0007](../adr/0007-reachability-checker.md)).

Along the way the servers also ran a private streaming service, so I could stream films to my
family in other cities without handing the stream to a provider like YouTube or Twitch. I tried
other tools too, on these servers and others (Amnezia VPN, an MTProto proxy, Tor, OONI Probe,
nginx-proxy-manager); these two are the servers I kept.

By 2026 they carried real users but existed only as hand-made configs and panel clicks. Phase 0
of this project was an audit of that setup before turning it into code.

## The snapshots

The state of both servers on 2026-11-21, before any of this repository's code touched them: OS,
memory, disk, listening ports, running services, and the findings that set the first phases'
priorities. Each file ends with what became of every finding: what stayed in use, what had served
its purpose and was retired, and what was exposed and got closed.

- [s1-msk.md](s1-msk.md): Server 1, the entry (Moscow)
- [s2-lt.md](s2-lt.md): Server 2 (Lithuania): monitoring, the bot, users abroad; the exit until 2026-12-04
- [s3-nl.md](s3-nl.md): Server 3, the hidden exit since 2026-12-04 (Netherlands, built from code)

Taken with [runbook 00](../runbooks/00-inventory-and-backup.md). Addresses, keys and domains are
replaced with placeholders. Today's state is described by the code in `ansible/`.
