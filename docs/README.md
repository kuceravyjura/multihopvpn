# Documentation map

Each kind of document has one job. Pick by what you want to do:

| You want to… | Read | Folder |
|---|---|---|
| Know what this is and how to start | the [project README](../README.md) | `/` |
| Do a task: install, change, recover | **runbooks**: numbered steps, how to check, how to undo | [runbooks/](runbooks/) |
| Know why it is built this way | **architecture decisions (ADRs)**, by theme | [adr/](adr/README.md) |
| Look up a fact: hosts, ports, history | **inventory** (reference) | [inventory/](inventory/) |
| Learn from what went wrong | **postmortems** (blameless: timeline, cause, fixes) | [postmortems/](postmortems/) |
| See results of tests and spikes | **test logs** | [tests/](tests/) |
| See what comes next | the [roadmap](roadmap.md); the finished first one in [archive/](archive/roadmap-1.md) | |
| Compare options before a decision | **research**: options written up, some never built | [research/](research/) |
| See how a finished project was carried out | **archive**: finished plans, kept for the record | [archive/](archive/) |

History of the code itself is in git: each change is a pull request with what, why and how it
was tested.
