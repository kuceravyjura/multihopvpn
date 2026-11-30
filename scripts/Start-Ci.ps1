<#
.SYNOPSIS
  CI on: starts the runner's WSL distro "homelab-ci" and keeps it running (ADR 0012).

.DESCRIPTION
  WSL stops a distro shortly after the last command started from Windows exits; a systemd
  service (the runner) does not keep it alive. So this starts a hidden keeper ("sleep infinity")
  that holds the distro up until scripts\Stop-Ci.ps1 (or wsl --terminate homelab-ci).
  Then waits for the runner service. No admin needed.
#>
param([string]$Name = 'homelab-ci')
$ErrorActionPreference = 'Stop'

$keeper = Get-CimInstance Win32_Process -Filter "Name = 'wsl.exe'" |
    Where-Object { $_.CommandLine -match "-d $Name .*sleep infinity" }
if (-not $keeper) {
    Start-Process wsl.exe -WindowStyle Hidden -ArgumentList @('-d', $Name, '-u', 'gha', '--cd', '~', '--exec', 'sleep', 'infinity')
}
for ($i = 0; $i -lt 30; $i++) {
    $state = (wsl.exe -d $Name -u root --cd '~' --exec systemctl is-active gha-runner) -replace "`0", ''
    if ($state -match 'active') { break }
    Start-Sleep 2
}
Write-Host "CI on: $Name running, runner service $state. GitHub shows it online within seconds." -ForegroundColor Green
Write-Host "Off again: .\scripts\Stop-Ci.ps1"
