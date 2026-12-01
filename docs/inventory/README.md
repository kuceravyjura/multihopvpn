# Inventory snapshots

The state of both servers as found on 2026-11-21, before any of this repository's code touched
them: OS, memory, disk, listening ports, running services, and the findings that set the first
phases' priorities. Each file ends with what became of every finding.

- [s1-msk.md](s1-msk.md): Server 1, the entry (Moscow)
- [s2-lt.md](s2-lt.md): Server 2, the exit (Lithuania)

Taken with [runbook 00](../runbooks/00-inventory-and-backup.md). Addresses, keys and domains are
replaced with placeholders. Today's state is described by the code in `ansible/`.
