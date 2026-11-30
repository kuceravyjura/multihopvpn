<#
.SYNOPSIS
  CI off: stops the runner's WSL distro "homelab-ci" and its keeper (ADR 0012).

.DESCRIPTION
  First stops the runner service, so it signs off from GitHub: killed without that, GitHub keeps
  its old session for several minutes and the next start waits ("A session for this runner
  already exists"). Then stops the distro. Memory is back once no WSL distro runs; pull-request
  checks wait until CI is on again.
#>
param([string]$Name = 'homelab-ci')
wsl.exe -d $Name -u root --cd '~' --exec systemctl stop gha-runner 2>$null | Out-Null
wsl.exe --terminate $Name | Out-Null
Write-Host "CI off: runner signed off, $Name stopped." -ForegroundColor Yellow
