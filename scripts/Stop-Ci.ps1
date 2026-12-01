<#
.SYNOPSIS
  CI off: stops the runner's WSL distro "homelab-ci" and its keeper (ADR 0012).

.DESCRIPTION
  Refuses while the runner is working on a job, or while a workflow run of this repository is
  queued or running (it would start on this runner next): stopping then cuts a deploy off midway
  (2026-12-01: a deploy queued behind lab-build was stopped on Server 2; no harm, by luck).
  -Force stops anyway.

  Then stops the runner service first, so it signs off from GitHub: killed without that, GitHub
  keeps its old session for several minutes and the next start waits ("A session for this runner
  already exists"). Then stops the distro. Memory is back once no WSL distro runs; pull-request
  checks wait until CI is on again.
#>
param([string]$Name = 'homelab-ci', [switch]$Force)

$running = (wsl.exe -l --running -q) -replace "`0", '' | ForEach-Object { $_.Trim() }
if ($running -notcontains $Name) { Write-Host "CI is already off ($Name is not running)."; return }

if (-not $Force) {
    $busy = @()
    # Runner.Worker exists only while a job runs.
    wsl.exe -d $Name -u root --cd '~' --exec pgrep -f Runner.Worker 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { $busy += 'the runner is working on a job' }
    # Runs waiting for the runner (e.g. a deploy queued behind another job); needs gh signed in.
    if (Get-Command gh -ErrorAction SilentlyContinue) {
        $repo = 'kuceravyjura/multihopvpn'
        foreach ($s in 'queued', 'in_progress', 'waiting') {
            $n = gh run list -R $repo -s $s -L 20 --json name,databaseId -q '.[] | "\(.name) \(.databaseId)"' 2>$null
            foreach ($r in $n) { if ($r) { $busy += "run $s`: $r" } }
        }
    } else { Write-Host "gh not found: cannot see queued runs, checking the runner only." -ForegroundColor DarkYellow }
    if ($busy) {
        Write-Host "CI NOT stopped:" -ForegroundColor Red
        $busy | ForEach-Object { Write-Host "  - $_" }
        Write-Host "Wait for it to finish (or cancel it on GitHub), then run this again. -Force stops anyway." -ForegroundColor Red
        exit 1
    }
}

wsl.exe -d $Name -u root --cd '~' --exec systemctl stop gha-runner 2>$null | Out-Null
wsl.exe --terminate $Name | Out-Null
Write-Host "CI off: runner signed off, $Name stopped." -ForegroundColor Yellow
