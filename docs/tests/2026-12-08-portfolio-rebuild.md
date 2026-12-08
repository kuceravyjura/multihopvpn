# Staging rebuild and client test

**Date:** 2026-12-08. **Source:** `f39ab63`. **Result:** passed.

Two disposable Hyper-V VMs booted from clean Debian 13 cloud images. The setup generator
created a fresh inventory and credentials. The build used the documented self-signed
certificate option for private lab addresses. Provisioning and setup reporting took
**9 min 26 s** after SSH became available.

| Check | Result |
|---|---|
| Initial Ansible pass | Both hosts provisioned with zero failures or unreachable hosts. |
| Second pass as the operations user | Two reported changes per host. SSH hardening updated the configuration and its handler reloaded SSH. |
| VLESS test client | HTTP 200 for both the direct and relayed test destinations. |
| WireGuard test client | HTTP 200 for both the direct and relayed test destinations. |
| Relay traffic | The exit's relay inbound counter increased by 54,855 bytes during the client test. |
| DNS-over-HTTPS | The staging AdGuard endpoint returned NOERROR with two answers for `example.com`. |

The drill used the repository and fresh staging credentials. The morning off-host Server 2
archive was checked separately for SQLite integrity and the presence of the AdGuard
configuration. Production state was not loaded into staging. The earlier
[off-host restore drill](2026-11-22-first-ansible-runs.md#phase-7-first-monthly-restore-drill-runbook-09)
records the separate recovery of saved state.

[Rebuild runbook](../runbooks/15-build-from-code.md) ·
[Client smoke test](../../scripts/lab-client-test.sh)
