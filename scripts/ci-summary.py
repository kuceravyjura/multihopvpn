#!/usr/bin/env python3
"""Safe summary of Ansible runs for GitHub (ADR 0012).

The repository is public, so are its Actions logs: Ansible's own output (item labels, diffs) can
show server addresses, domains or tokens. The full logs stay on the runner; GitHub only gets this:
per host the result, the counts from PLAY RECAP and the NAMES of tasks that changed or failed.

  ci-summary.py TITLE HOST=LOGFILE [HOST=LOGFILE ...]      (markdown on stdout)
"""
import re
import sys

TASK = re.compile(r"^(?:TASK|RUNNING HANDLER) \[(.+?)\]")
RECAP = re.compile(r"^(\S+)\s*:\s*ok=(\d+)\s+changed=(\d+)\s+unreachable=(\d+)\s+failed=(\d+)")


def summarize(host, path):
    task, changed, failed, recap = None, [], [], None
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return f"### {host}\n\nno log (the run did not start)\n", False
    for line in lines:
        m = TASK.match(line)
        if m:
            task = m.group(1)
            continue
        if task and line.startswith(("changed:", "changed ")) and task not in changed:
            changed.append(task)
        if task and line.startswith(("fatal:", "failed:")) and task not in failed:
            failed.append(task)
        m = RECAP.match(line)
        if m and m.group(1) == host:
            recap = dict(zip(("ok", "changed", "unreachable", "failed"), map(int, m.groups()[1:])))
    good = recap is not None and recap["failed"] == 0 and recap["unreachable"] == 0
    out = [f"### {host}: " + ("no changes" if good and not changed else
                              f"{len(changed)} task(s) would change / changed" if good else "FAILED")]
    if recap:
        out.append(f"\nok {recap['ok']}, changed {recap['changed']}, unreachable {recap['unreachable']}, "
                   f"failed {recap['failed']}")
    else:
        out.append("\nno PLAY RECAP: the run stopped early")
    if changed:
        out.append("\n" + "\n".join(f"- {t}" for t in changed))
    if failed:
        out.append("\n**Failed:**\n" + "\n".join(f"- {t}" for t in failed))
    return "\n".join(out) + "\n", good


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    title, pairs = sys.argv[1], sys.argv[2:]
    parts, all_good = [f"## {title}\n"], True
    for p in pairs:
        host, _, path = p.partition("=")
        text, good = summarize(host, path)
        parts.append(text)
        all_good &= good
    parts.append("\n<sub>Task names and counts only; full logs stay on the runner (`~/ci-logs/`), "
                 "because this repository's Actions logs are public.</sub>")
    print("\n".join(parts))
    sys.exit(0 if all_good else 1)


if __name__ == "__main__":
    main()
