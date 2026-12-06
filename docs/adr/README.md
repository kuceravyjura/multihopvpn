# Architecture decisions (ADRs)

An **ADR (Architecture Decision Record)** records one decision: the problem and its constraints
(**Context**), what was chosen and what was not (**Decision**), and what that makes easier or
harder (**Consequences**). It answers "why is it like this?" a year later.

How they are kept here:
- **One decision per record, numbered in order, never renumbered.** Code, runbooks and commits
  refer to them by number.
- **Append-only.** When a decision changes, a new ADR replaces the old one, and the old one's
  status line says "replaced by NNNN"; the old text stays as it was. Only the status line is
  updated over time.
- **Decisions, not diaries.** How a decision was carried out lives in the runbooks, test logs and
  plans the ADR links to.
- New records start from [template.md](template.md).

## By theme

| Theme | ADR | Decision | Status |
|---|---|---|---|
| **Access and security** | [0001](0001-management-overlay.md) | Management only over a WireGuard network | accepted |
| | [0002](0002-firewall-own-nftables-table.md) | Firewall in its own nftables table (beside Docker's) | accepted |
| | [0003](0003-panel-state-and-admin-access.md) | Panel state and admin access | accepted |
| **Traffic and disguise** | [0006](0006-reality-camouflage.md) | Reality camouflage as popular sites | accepted |
| | [0008](0008-relay-by-block-list.md) | Relay through the entry country by block list | accepted |
| **Users** | [0004](0004-per-user-dns-identity.md) | Per-user DNS identity | deferred |
| | [0009](0009-traffic-stats.md) | Traffic per user from the panel database | accepted |
| | [0010](0010-users-from-telegram.md) | Users managed from Telegram | accepted |
| | [0015](0015-subscriptions.md) | One subscription link per person, inside the tunnel, swappable backend | proposed |
| **Monitoring** | [0005](0005-monitoring-placement.md) | Where monitoring runs | accepted |
| | [0007](0007-reachability-checker.md) | Website reachability checker | accepted |
| **Automation and delivery** | [0011](0011-panels-from-code.md) | Panel structure from code | accepted |
| | [0012](0012-ci-runner.md) | CI: plan on pull requests, deploy after merge, home runner | accepted |
| | [0013](0013-one-command-setup.md) | One-command setup for a new owner | accepted |
| **Scale** | [0014](0014-fleet.md) | A fleet: Remnawave, N entries and M exits, proven in the lab | see record |
