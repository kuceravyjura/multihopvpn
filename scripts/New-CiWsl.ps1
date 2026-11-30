<#
.SYNOPSIS
  Creates the CI runner's own WSL distro "homelab-ci" (ADR 0012, option A). No admin needed.

.DESCRIPTION
  A separate Debian distro next to your everyday one, cut off from Windows:
    - no Windows drives (/mnt/c, /mnt/h ...) and no Windows programs or PATH,
    - systemd on (the runner runs as a service), default user "gha" (no sudo, no password).
  Setup steps later run as root inside it (wsl -u root); the runner itself runs as gha.
  Refuses to touch an existing distro of that name.

  On:  wsl -d homelab-ci -- true        Off: wsl --terminate homelab-ci
  Remove completely: wsl --unregister homelab-ci

.EXAMPLE
  .\scripts\New-CiWsl.ps1
#>
param(
    [string]$Name = 'homelab-ci',
    [string]$Distro = 'Debian'
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::Unicode          # wsl.exe -l writes UTF-16
$OutputEncoding = New-Object System.Text.UTF8Encoding $false   # what we pipe into Linux: UTF-8, no BOM

$have = (wsl.exe -l -q) -replace "`0", '' | Where-Object { $_.Trim() -eq $Name }
if ($have) { throw "WSL distro '$Name' already exists. Remove it first (wsl --unregister $Name) to recreate it." }

Write-Host "Installing $Distro as '$Name' (downloads the image from Microsoft)..." -ForegroundColor Cyan
wsl.exe --install $Distro --name $Name --no-launch --web-download
if ($LASTEXITCODE -ne 0) { throw "wsl --install failed ($LASTEXITCODE)" }

$setup = @'
set -eu
id gha >/dev/null 2>&1 || useradd --create-home --shell /bin/bash gha
cat > /etc/wsl.conf <<'EOF'
# homelab-ci (ADR 0012): the CI runner's distro, cut off from Windows.
[boot]
systemd = true

[automount]
enabled = false
mountFsTab = false

[interop]
enabled = false
appendWindowsPath = false

[user]
default = gha
EOF
. /etc/os-release; echo "installed: $PRETTY_NAME"
'@
$setup -replace "`r", '' | wsl.exe -d $Name -u root -- sh -s
if ($LASTEXITCODE -ne 0) { throw "first setup inside $Name failed ($LASTEXITCODE)" }

wsl.exe --terminate $Name | Out-Null
# The first start (above) still mounted the Windows drives and left their folders; with the new
# settings they stay unmounted, so remove the empty folders.
'for d in /mnt/?; do mountpoint -q "$d" || rmdir "$d" 2>/dev/null; done; ls -A /mnt' | wsl.exe -d $Name -u root -- sh -s
wsl.exe --terminate $Name | Out-Null
Write-Host "Done. '$Name' is stopped; start it with: wsl -d $Name -- true" -ForegroundColor Green
