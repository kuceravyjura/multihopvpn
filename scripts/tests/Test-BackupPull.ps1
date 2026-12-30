$ErrorActionPreference = 'Stop'
$root = Join-Path ([IO.Path]::GetTempPath()) ('homelab-backup-test-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $root | Out-Null
$global:hlFixtureFile = Join-Path $root 'source'
[IO.File]::WriteAllText($global:hlFixtureFile, 'synthetic archive bytes')
$global:hlFixtureHash = (Get-FileHash $global:hlFixtureFile -Algorithm SHA256).Hash.ToLowerInvariant()
$global:hlFixtureTransfers = 0
$global:hlFixtureFailTransfer = $false
function ssh {
    $global:LASTEXITCODE = 0
    if ($args[-1] -like 'ls *') { return '/var/backups/homelab/fixture.tar.gz' }
    if ($args[-1] -like 'sha256sum *') { return "$global:hlFixtureHash  /var/backups/homelab/fixture.tar.gz" }
    throw 'Unexpected fixture SSH command'
}
function scp {
    $global:hlFixtureTransfers++
    if ($global:hlFixtureFailTransfer) { [IO.File]::WriteAllText($args[-1], 'partial'); $global:LASTEXITCODE = 1 }
    else { [IO.File]::Copy($global:hlFixtureFile, $args[-1]); $global:LASTEXITCODE = 0 }
}
$backup = Join-Path (Split-Path $PSScriptRoot -Parent) 'Backup-Vps.ps1'
$dest = Join-Path $root 'backups'
try {
    & $backup -Latest -Hosts fixture -Destination $dest
    $local = Join-Path $dest ((Get-Date -Format 'yyyy-MM-dd') + '/fixture/fixture.tar.gz')
    if ((Get-FileHash $local).Hash -ne $global:hlFixtureHash) { throw 'incorrect downloaded contents' }
    & $backup -Latest -Hosts fixture -Destination $dest
    if ($global:hlFixtureTransfers -ne 1) { throw 'verified existing file was unnecessarily transferred' }
    [IO.File]::WriteAllText($local, 'damaged existing archive')
    $global:hlFixtureFailTransfer = $true
    $failed = $false
    try { & $backup -Latest -Hosts fixture -Destination $dest } catch { $failed = $true }
    if (-not $failed -or [IO.File]::ReadAllText($local) -ne 'damaged existing archive') { throw 'failed transfer incorrectly published' }
    $global:hlFixtureFailTransfer = $false
    & $backup -Latest -Hosts fixture -Destination $dest
    if ((Get-FileHash $local).Hash -ne $global:hlFixtureHash) { throw 'retry did not replace damaged download' }
    Write-Host 'PASS interrupted transfer, verified retry and preservation of damaged artifact'
} finally {
    # Remove only this test's newly allocated temporary folder.
    $resolved = (Resolve-Path -LiteralPath $root).Path
    if ($resolved.StartsWith([IO.Path]::GetTempPath(), [StringComparison]::OrdinalIgnoreCase) -and (Split-Path $resolved -Leaf) -match '^homelab-backup-test-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
