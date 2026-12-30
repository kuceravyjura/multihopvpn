<#
.SYNOPSIS
  Scheduled recovery-kit run: pull the newest nightly server backups, then upload the encrypted
  kit to Google Drive (homelab-kit in WSL). Logs to backups\recovery\kit.log.
#>
$ErrorActionPreference = 'Continue'
$root = Split-Path $PSScriptRoot -Parent
$log = Join-Path $root 'backups\recovery\kit.log'
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null
function Write-Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Tee-Object -FilePath $log -Append }

Write-Log '--- start'
$failed = @()
# Pull independently so an unavailable legacy host cannot skip the active bot host.
foreach ($server in 'vps1', 'vps3', 'vps2') {
    try { & (Join-Path $PSScriptRoot 'Backup-Vps.ps1') -Latest -Hosts $server *>&1 | ForEach-Object { Write-Log $_ } }
    catch { $failed += $server; Write-Log "backup pull failed for $server (continuing other local pulls)" }
}

if ($failed.Count) {
    Write-Log "--- incomplete pull ($($failed -join ',')); no offsite success reported"
    exit 1
}

wsl.exe -d Ubuntu-24.04 -- homelab-kit *>&1 | ForEach-Object { Write-Log $_ }
Write-Log "--- end (homelab-kit exit code $LASTEXITCODE)"
exit $LASTEXITCODE
