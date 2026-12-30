<#
.SYNOPSIS
  Pulls a fresh state backup from each VPS to backups\<date>\<host>\.

.DESCRIPTION
  Uses the Windows OpenSSH client over the wg-mgmt tunnel. Each name in -Hosts must be a
  Host entry in ~/.ssh/config that logs in as the admin user (root login is off):

    Host vps2
        HostName 10.99.0.12
        User ops
        IdentityFile ~/.ssh/id_ed25519

  Hosts with the backup role run /usr/local/sbin/homelab-backup (the same script as the
  nightly timer) and the new archive is downloaded. Hosts without it fall back to the
  phase-0 collector (scripts/collect-backup.sh).

  The backups folder is git-ignored: it holds client keys and password hashes.

.EXAMPLE
  .\scripts\Backup-Vps.ps1
  .\scripts\Backup-Vps.ps1 -Hosts vps2  # legacy host while available
  .\scripts\Backup-Vps.ps1 -Latest      # newest nightly archive only (used by the scheduled task)
#>
param(
    [string[]]$Hosts = @('vps1', 'vps3', 'vps2'),
    [string]$Destination = (Join-Path $PSScriptRoot '..\backups'),
    # Download the newest nightly archive instead of making a new one (scheduled runs).
    [switch]$Latest
)

$ErrorActionPreference = 'Stop'
$collector = Join-Path $PSScriptRoot 'collect-backup.sh'
$stamp = Get-Date -Format 'yyyy-MM-dd'

function Assert-ArchivePath([string]$Path) {
    if ($Path -notmatch '^(/var/backups/homelab/[a-zA-Z0-9_.-]+\.tar\.gz|/tmp/homelab-backup-[a-zA-Z0-9_.-]+\.tgz)$') {
        throw 'Unexpected remote archive path.'
    }
}

function Receive-Archive([string]$HostAlias, [string]$Remote, [string]$Directory) {
    Assert-ArchivePath $Remote
    $hashLine = @(ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -oConnectTimeout=15 $HostAlias "sha256sum -- '$Remote'")
    if ($LASTEXITCODE -ne 0 -or $hashLine.Count -ne 1 -or $hashLine[0] -notmatch '^([0-9a-f]{64})  ') {
        throw "[$HostAlias] cannot verify remote archive hash"
    }
    $hash = $Matches[1]
    $local = Join-Path $Directory (Split-Path $Remote -Leaf)
    if ((Test-Path -LiteralPath $local -PathType Leaf) -and (Get-FileHash -LiteralPath $local -Algorithm SHA256).Hash -eq $hash) {
        Write-Host "[$HostAlias] verified archive already here: $local"
        return
    }
    $part = "$local.$([Guid]::NewGuid().ToString('N')).part"
    scp -q -oBatchMode=yes -oStrictHostKeyChecking=yes -oConnectTimeout=15 "${HostAlias}:$Remote" $part
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $part -PathType Leaf)) { throw "[$HostAlias] download failed; partial file retained" }
    if ((Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash -ne $hash) { throw "[$HostAlias] archive hash mismatch; partial file retained" }
    if (Test-Path -LiteralPath $local) {
        # Preserve a corrupt/incomplete previous download; the final name is reserved for verified data.
        [IO.File]::Move($local, "$local.$([Guid]::NewGuid().ToString('N')).invalid.part")
    }
    [IO.File]::Move($part, $local)
    Write-Host "[$HostAlias] verified archive saved to $Directory" -ForegroundColor Green
}

foreach ($h in $Hosts) {
    if ($h -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_.-]*$') { throw 'Invalid SSH alias.' }
    $dir = Join-Path $Destination (Join-Path $stamp $h)
    New-Item -ItemType Directory -Force -Path $dir | Out-Null

    if ($Latest) {
        $remoteTgz = [string](ssh -oBatchMode=yes -oStrictHostKeyChecking=yes -oConnectTimeout=15 $h 'ls -t /var/backups/homelab/*.tar.gz | head -1' | Select-Object -Last 1)
        $remoteTgz = $remoteTgz.Trim()
        if ($LASTEXITCODE -ne 0 -or -not $remoteTgz) { throw "[$h] no nightly archive found" }
        Receive-Archive $h $remoteTgz $dir
        continue
    }

    ssh $h 'test -f /usr/local/sbin/homelab-backup'
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[$h] running homelab-backup"
        $output = ssh $h 'sudo -n /usr/local/sbin/homelab-backup'
        if ($LASTEXITCODE -ne 0) { throw "[$h] homelab-backup failed:`n$output" }
        # Last line: "<path> <size>". The archive is root:ops 0640, so no cleanup is needed:
        # the server keeps its own 7-day rotation.
        $remoteTgz = (($output | Select-Object -Last 1).Trim() -split ' ')[0]
        $cleanup = $false
    }
    else {
        Write-Host "[$h] no backup role yet, using the collector"
        scp -q $collector "${h}:/tmp/collect-backup.sh"
        if ($LASTEXITCODE -ne 0) { throw "[$h] upload failed" }
        $output = ssh $h 'sudo -n bash /tmp/collect-backup.sh; rc=$?; rm -f /tmp/collect-backup.sh; exit $rc'
        if ($LASTEXITCODE -ne 0) { throw "[$h] collector failed:`n$output" }
        $remoteTgz = ($output | Select-Object -Last 1).Trim()
        Assert-ArchivePath $remoteTgz
        ssh $h "sudo -n chown `$(id -un) '$remoteTgz'" | Out-Null
        $cleanup = $true
    }

    Write-Host "[$h] downloading $remoteTgz"
    Receive-Archive $h $remoteTgz $dir
    if ($cleanup) { ssh $h "rm -f '$remoteTgz'" | Out-Null }
    Write-Host "[$h] saved to $dir" -ForegroundColor Green
}
