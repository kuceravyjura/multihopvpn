# Documentation map

Start with the project README for the architecture, operating model, and evidence. The
tables and links below are useful when following a specific decision or procedure.

| You want to… | Read | Folder |
|---|---|---|
| Know what this is and how to start | the [project README](../README.md) | `/` |
| Do a task: install, change, recover | **runbooks**: numbered steps, how to check, how to undo | [runbooks/](runbooks/) |
| Know why it is built this way | **architecture decisions (ADRs)**, by theme | [adr/](adr/README.md) |
| Look up a fact: hosts, ports, history | **inventory** (reference) | [inventory/](inventory/) |
| Follow an incident from diagnosis to recovery | [Relay exit replacement](postmortems/2026-12-04-relay-exit-unreachable.md), [panel sync outage](postmortems/2026-11-22-panel-node-sync-storm.md) | [postmortems/](postmortems/) |
| See a real client test or recovery drill | [Fresh staging rebuild](tests/2026-12-08-portfolio-rebuild.md), [off-host restore](tests/2026-11-22-first-ansible-runs.md#phase-7-first-monthly-restore-drill-runbook-09) | [tests/](tests/) |
| See what comes next | the [roadmap](roadmap.md); the finished first one in [archive/](archive/roadmap-1.md) | |
| Compare options before a decision | **research**: options written up, some never built | [research/](research/) |
| See how a finished project was carried out | **archive**: finished plans, kept for the record | [archive/](archive/) |

Pull requests record the change, its rationale, and the available verification.
