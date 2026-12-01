<#
.SYNOPSIS
  Creates or removes lab VMs from Debian 13's cloud image, with no installer and no clicks
  (ADR 0014 step 1). Runs as your own user, without elevation (needs "Hyper-V Administrators").

.DESCRIPTION
  Each VM gets:
  - a differencing disk on the shared base image (H:\Hyper-V\Lab\base\*.vhdx): created in a
    second, a few hundred MB once booted;
  - a cloud-init seed ISO (NoCloud, volume CIDATA): hostname, fixed address, root's SSH keys
    (the inventory's admin_ssh_public_keys), password login off;
  - a fixed MAC derived from its address, so the network config matches the right adapter;
  - Generation 2, Secure Boot with the Microsoft UEFI CA (Debian's shim), static memory,
    automatic checkpoints off, and a note marking it as made by this script.

  -Remove deletes only VMs carrying that note, with their folders. It never touches VMs made
  another way (the checkpointed lab pair, the CI VM).

  Before creating a VM, the address must not answer: the home router's DHCP pool must leave
  the lab's range free (runbook 15).

.EXAMPLE
  .\homelab-vms\New-LabFleet.ps1 -Node @{ Name = 'lab-probe'; Ip = '192.168.0.80'; MemoryMB = 512 }

.EXAMPLE
  .\homelab-vms\New-LabFleet.ps1 -Name lab-probe -Remove

.EXAMPLE
  # The lab pair for lab-build, fresh every time (runbook 15):
  .\homelab-vms\New-LabFleet.ps1 -Fleet .\homelab-vms\lab-pair.psd1 -Recreate
#>
[CmdletBinding()]
param(
    [hashtable[]]$Node,
    [string]$Fleet,                       # a .psd1 with Nodes = @( @{ Name; Ip; MemoryMB; Cpu }, ... )
    [string[]]$Name,
    [switch]$Remove,
    [switch]$Recreate,                    # remove this script's VMs of the same names, then create
    [string]$Root       = 'H:\Hyper-V\Lab',
    [string]$BaseImage  = 'H:\Hyper-V\Lab\base\debian-13-genericcloud-amd64.vhdx',
    [string]$SwitchName = 'LabExternal',
    [string]$Gateway    = '192.168.0.1',
    [int]$PrefixLength  = 24,
    [string[]]$Dns      = @('1.1.1.1', '9.9.9.9'),
    [string]$KeysFrom   = (Join-Path $PSScriptRoot '..\ansible\inventories\home\group_vars\all\main.yml'),
    [int]$BootTimeoutSec = 240
)
$ErrorActionPreference = 'Stop'
$Marker = 'homelab-fleet: made by homelab-vms/New-LabFleet.ps1'

if ($Fleet) {
    $Node = @((Import-PowerShellDataFile -Path $Fleet).Nodes)
}

# --- remove -------------------------------------------------------------------------
if ($Remove -or $Recreate) {
    if (-not $Name) { $Name = @($Node | ForEach-Object { $_.Name }) }
    if (-not $Name) { throw 'Give -Name (or -Node / -Fleet) of the VMs to remove.' }
    foreach ($n in $Name) {
        $vm = Get-VM -Name $n -ErrorAction SilentlyContinue
        if (-not $vm) { Write-Host "${n}: not there"; continue }
        if ($vm.Notes -ne $Marker) { throw "${n} was not made by this script; not removing it." }
        if ($vm.State -ne 'Off') { Stop-VM -VM $vm -TurnOff -Force }
        Remove-VM -VM $vm -Force
        Remove-Item -Recurse -Force (Join-Path $Root "vms\$n") -ErrorAction SilentlyContinue
        Write-Host "${n}: removed (VM, disk, seed)"
    }
    if ($Remove) { return }
}

# --- helpers ------------------------------------------------------------------------
function Get-AdminKeys {
    $keys = Select-String -Path $KeysFrom -Pattern '"(ssh-(ed25519|rsa) [A-Za-z0-9+/=]+)"' -AllMatches |
            ForEach-Object { $_.Matches } | ForEach-Object { $_.Groups[1].Value }
    if (-not $keys) { throw "No SSH public keys found in $KeysFrom" }
    $keys
}

function Get-MacFromIp([string]$Ip) {
    # Hyper-V's own prefix 00-15-5D, then 02 and the last two octets: stable per address.
    $o = $Ip.Split('.')
    '00155D02{0:X2}{1:X2}' -f [int]$o[2], [int]$o[3]
}

function New-SeedIso([string]$SourceDir, [string]$IsoPath) {
    # IMAPI2 (built into Windows, no admin): ISO 9660 + Joliet, volume label CIDATA.
    if (-not ('HomelabIso.Writer' -as [type])) {
        Add-Type -TypeDefinition @'
using System; using System.IO; using System.Runtime.InteropServices.ComTypes;
namespace HomelabIso { public static class Writer {
  public static void Save(object stream, string path) {
    IStream s = (IStream)stream; byte[] buf = new byte[65536]; IntPtr read = System.Runtime.InteropServices.Marshal.AllocHGlobal(4);
    try { using (FileStream f = File.Create(path)) { while (true) {
      s.Read(buf, buf.Length, read); int n = System.Runtime.InteropServices.Marshal.ReadInt32(read);
      if (n == 0) break; f.Write(buf, 0, n); } } }
    finally { System.Runtime.InteropServices.Marshal.FreeHGlobal(read); } } } }
'@
    }
    $fs = New-Object -ComObject IMAPI2FS.MsftFileSystemImage
    $fs.FileSystemsToCreate = 3          # ISO 9660 + Joliet
    $fs.VolumeName = 'CIDATA'
    $fs.Root.AddTree($SourceDir, $false)
    $img = $fs.CreateResultImage()
    [HomelabIso.Writer]::Save($img.ImageStream, $IsoPath)
}

function Wait-Ssh([string]$Ip, [int]$TimeoutSec) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        $c = New-Object System.Net.Sockets.TcpClient
        try { if ($c.ConnectAsync($Ip, 22).Wait(2000) -and $c.Connected) { return $true } } catch {} finally { $c.Dispose() }
        Start-Sleep -Seconds 3
    }
    $false
}

# --- create -------------------------------------------------------------------------
if (-not $Node) { throw 'Give -Node @{ Name=...; Ip=...; MemoryMB=...; Cpu=... } (one or more).' }
if (-not (Test-Path $BaseImage)) { throw "Base image missing: $BaseImage (runbook 15)." }
if (-not (Get-VMSwitch -Name $SwitchName -ErrorAction SilentlyContinue)) { throw "Switch '$SwitchName' missing." }
$keys = @(Get-AdminKeys)

foreach ($n in $Node) {
    $vmName = $n.Name; $ip = $n.Ip
    $mem = if ($n.MemoryMB) { [int]$n.MemoryMB } else { 1024 }
    $cpu = if ($n.Cpu) { [int]$n.Cpu } else { 1 }
    if (Get-VM -Name $vmName -ErrorAction SilentlyContinue) { Write-Host "${vmName}: exists, skipped"; continue }
    if (Test-Connection -ComputerName $ip -Count 1 -Quiet) { throw "$ip already answers: refusing to create $vmName." }

    $dir  = Join-Path $Root "vms\$vmName"
    $seed = Join-Path $dir 'seed'
    New-Item -ItemType Directory -Force -Path $seed | Out-Null
    $mac = Get-MacFromIp $ip
    $macColon = ($mac -split '(..)' -ne '' ) -join ':'

    # cloud-init NoCloud seed
    $instance = "$vmName-$(Get-Date -Format yyyyMMddHHmmss)"
    Set-Content -Encoding ascii -Path "$seed\meta-data" -Value "instance-id: $instance`nlocal-hostname: $vmName`n"
    $keyLines = ($keys | ForEach-Object { "      - $_" }) -join "`n"
    Set-Content -Encoding ascii -Path "$seed\user-data" -Value @"
#cloud-config
hostname: $vmName
disable_root: false
users:
  - name: root
    ssh_authorized_keys:
$keyLines
ssh_pwauth: false
"@
    $dnsList = ($Dns | ForEach-Object { $_ }) -join ', '
    Set-Content -Encoding ascii -Path "$seed\network-config" -Value @"
version: 2
ethernets:
  lan0:
    match:
      macaddress: "$($macColon.ToLower())"
    set-name: eth0
    addresses: [$ip/$PrefixLength]
    routes:
      - to: default
        via: $Gateway
    nameservers:
      addresses: [$dnsList]
"@
    $iso = Join-Path $dir 'seed.iso'
    New-SeedIso -SourceDir $seed -IsoPath $iso

    # disk and VM
    $vhd = Join-Path $dir "$vmName.vhdx"
    New-VHD -Path $vhd -ParentPath $BaseImage -Differencing | Out-Null
    New-VM -Name $vmName -Generation 2 -Path $dir -MemoryStartupBytes ($mem * 1MB) -VHDPath $vhd -SwitchName $SwitchName | Out-Null
    Set-VMMemory    -VMName $vmName -DynamicMemoryEnabled $false
    Set-VMProcessor -VMName $vmName -Count $cpu
    Set-VMNetworkAdapter -VMName $vmName -StaticMacAddress $mac
    Set-VM -Name $vmName -AutomaticCheckpointsEnabled $false -AutomaticStopAction ShutDown -Notes $Marker
    Set-VMFirmware -VMName $vmName -EnableSecureBoot On -SecureBootTemplate MicrosoftUEFICertificateAuthority
    Add-VMDvdDrive -VMName $vmName -Path $iso
    Set-VMFirmware -VMName $vmName -FirstBootDevice (Get-VMHardDiskDrive -VMName $vmName)
    Start-VM -Name $vmName

    $t = Get-Date
    if (Wait-Ssh $ip $BootTimeoutSec) {
        Write-Host ("{0}: up at {1} (SSH answers after {2:N0} s)" -f $vmName, $ip, ((Get-Date) - $t).TotalSeconds) -ForegroundColor Green
    } else {
        throw "$vmName did not answer on ${ip}:22 within $BootTimeoutSec s (check its console in Hyper-V Manager)."
    }
}
