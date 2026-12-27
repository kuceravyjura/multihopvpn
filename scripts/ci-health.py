#!/usr/bin/env python3
"""Health check after a CI deploy (ADR 0012): the monitoring on Server 3 must agree all is well.

Passes when every blackbox probe succeeds and no alert of severity warning or critical is firing
(Watchdog and info alerts are ignored), checked over the management tunnel. A probe that could not
run at all (its blackbox exporter down, or "Unknown module") has no probe_success, only a failed
scrape (up == 0): that counts as failed too, or a missing probe would pass silently. Retries for a few
minutes, because a deploy restarts exporters and alerts need their "for:" time to clear.
Prints only counts and alert names (the repository's Actions logs are public).

  ci-health.py [--prometheus http://10.99.0.13:9090] [--minutes 5]
"""
import argparse
from datetime import datetime
import json
import sys
import time
import urllib.parse
import urllib.request


def query(base, q):
    url = f"{base}/api/v1/query?" + urllib.parse.urlencode({"query": q})
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.load(r)["data"]["result"]


def check(base):
    probes = query(base, "probe_success")
    bad_probes = [p["metric"].get("probe", "?") for p in probes if p["value"][1] != "1"]
    # Probe jobs Prometheus could not scrape: named by job, as they have no probe_success.
    scrapes = query(base, 'up{job=~"probe_.*"}')
    unscraped = sorted(s["metric"]["job"].removeprefix("probe_") + " (not scraped)"
                       for s in scrapes if s["value"][1] != "1")
    bad_probes += unscraped
    probes = {p["metric"].get("probe", "?") for p in probes} | {u.split(" ")[0] for u in unscraped}
    if "s1-relay-traffic" not in probes:
        bad_probes.append("s1-relay-traffic (missing)")
        probes.add("s1-relay-traffic")
    alerts = query(base, 'ALERTS{alertstate="firing", severity=~"warning|critical"}')
    firing = sorted({a["metric"].get("alertname", "?") for a in alerts})
    return len(probes), bad_probes, firing


def ready(targets, now, since=0):
    # Match the active configuration, not the previous collector's retained series.
    expected = {(job, host) for job in ("node", "reach", "xui") for host in ("s1-msk", "s3-nl")}
    expected.update((job, "") for job in ("prometheus", "alertmanager", "probe_s1-relay-traffic"))
    actual = {(t["labels"]["job"], t["labels"].get("host", "")) for t in targets}
    if actual != expected or len(targets) != len(expected):
        return False
    for target in targets:
        if target["health"] != "up":
            return False
        last = datetime.fromisoformat(target["lastScrape"].replace("Z", "+00:00")).timestamp()
        # Allow one missed scheduling slot on the slowest (60 second) jobs.
        if not max(since, now - 120) <= last <= now + 5:
            return False
    return True


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--prometheus", default="http://10.99.0.13:9090")
    a.add_argument("--minutes", type=float, default=5)
    a.add_argument("--after-start", action="store_true", help="Require a new scrape of every target")
    args = a.parse_args()
    since = time.time() if args.after_start else 0
    end = time.time() + args.minutes * 60
    while True:
        try:
            with urllib.request.urlopen(args.prometheus + "/api/v1/targets?state=active", timeout=10) as r:
                targets = json.load(r)["data"]["activeTargets"]
            if ready(targets, time.time(), since):
                n, bad, firing = check(args.prometheus)
            else:
                n, bad, firing = 0, ["waiting for nine fresh, healthy targets"], []
            ok = n > 0 and not bad and not firing
            print(f"probes {max(0, n - len(bad))}/{n} ok; firing: {', '.join(firing) or 'none'}" if n
                  else "Waiting for fresh target scrapes", flush=True)
        except Exception as e:  # monitoring itself unreachable counts as unhealthy
            ok, bad, firing = False, ["prometheus unreachable"], []
            print(f"prometheus unreachable: {type(e).__name__}", flush=True)
        if ok:
            print("healthy")
            return 0
        if time.time() > end:
            print("NOT healthy: " + ", ".join(bad + firing))
            return 1
        time.sleep(30)


if __name__ == "__main__":
    sys.exit(main())
