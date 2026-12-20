#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Offline staging helper for WOA-Driver-Piano drivers into a mounted WinPE or
    Windows 11 ARM64 image for Xiaomi Pad 8 Pro (piano / SM8750).

.DESCRIPTION
    Copies PianoTouch and PianoWcn7860 binaries from a local checkout of
    xiaomi-pad-8-pro-development/WOA-Driver-Piano into the target Windows image,
    registers boot-start services in the offline SYSTEM hive, and optionally
    enables testsigning in the target BCD store.

.EXAMPLE
    .\prepare_winpe_drivers.ps1 -TargetRoot X:\ -WoaRepoPath C:\src\WOA-Driver-Piano -BcdPath S:\EFI\Microsoft\Boot\BCD
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$TargetRoot,

    [Parameter(Mandatory = $true)]
    [string]$WoaRepoPath,

    [string]$BcdPath = ""
)

$ErrorActionPreference = "Stop"

$sysDrivers = Join-Path $TargetRoot "Windows\System32\drivers"
$sysHive    = Join-Path $TargetRoot "Windows\System32\config\SYSTEM"

if (-not (Test-Path $sysHive)) {
    throw "Offline SYSTEM hive not found at: $sysHive"
}
if (-not (Test-Path $sysDrivers)) {
    throw "Target drivers directory not found at: $sysDrivers"
}

$wcnSys   = Join-Path $WoaRepoPath "PianoWcn7860\PianoWcn7860.sys"
$touchSys = Join-Path $WoaRepoPath "PianoTouch\PianoTouch.sys"

if (Test-Path $wcnSys) {
    Copy-Item -Force $wcnSys (Join-Path $sysDrivers "PianoWcn7860.sys")
    Write-Host "Copied PianoWcn7860.sys"
} else {
    Write-Warning "PianoWcn7860.sys not found at $wcnSys (build it first with PianoWcn7860/build.sh)"
}

if (Test-Path $touchSys) {
    Copy-Item -Force $touchSys (Join-Path $sysDrivers "PianoTouch.sys")
    Write-Host "Copied PianoTouch.sys"
} else {
    Write-Warning "PianoTouch.sys not found at $touchSys (build PianoTouch first)"
}

reg load HKLM\PIANO_SYS $sysHive | Out-Null
try {
    if (Test-Path (Join-Path $sysDrivers "PianoWcn7860.sys")) {
        reg add "HKLM\PIANO_SYS\ControlSet001\Services\PianoWcn7860" /v Type /t REG_DWORD /d 1 /f | Out-Null
        reg add "HKLM\PIANO_SYS\ControlSet001\Services\PianoWcn7860" /v Start /t REG_DWORD /d 0 /f | Out-Null
        reg add "HKLM\PIANO_SYS\ControlSet001\Services\PianoWcn7860" /v ErrorControl /t REG_DWORD /d 0 /f | Out-Null
        reg add "HKLM\PIANO_SYS\ControlSet001\Services\PianoWcn7860" /v ImagePath /t REG_EXPAND_SZ /d "\SystemRoot\System32\drivers\PianoWcn7860.sys" /f | Out-Null
        Write-Host "Registered PianoWcn7860 service in offline SYSTEM hive"
    }
    if (Test-Path (Join-Path $sysDrivers "PianoTouch.sys")) {
        reg add "HKLM\PIANO_SYS\ControlSet001\Services\PianoTouch" /v Type /t REG_DWORD /d 1 /f | Out-Null
        reg add "HKLM\PIANO_SYS\ControlSet001\Services\PianoTouch" /v Start /t REG_DWORD /d 0 /f | Out-Null
        reg add "HKLM\PIANO_SYS\ControlSet001\Services\PianoTouch" /v ErrorControl /t REG_DWORD /d 0 /f | Out-Null
        reg add "HKLM\PIANO_SYS\ControlSet001\Services\PianoTouch" /v ImagePath /t REG_EXPAND_SZ /d "\SystemRoot\System32\drivers\PianoTouch.sys" /f | Out-Null
        Write-Host "Registered PianoTouch service in offline SYSTEM hive"
    }
} finally {
    [gc]::Collect()
    reg unload HKLM\PIANO_SYS | Out-Null
}

if ($BcdPath -ne "") {
    if (-not (Test-Path $BcdPath)) {
        throw "BCD store not found at: $BcdPath"
    }
    bcdedit /store $BcdPath /set "{default}" testsigning on | Out-Null
    bcdedit /store $BcdPath /set "{default}" nointegritychecks on | Out-Null
    Write-Host "Enabled testsigning and nointegritychecks in BCD: $BcdPath"
}

Write-Host "PIANO_WINPE_DRIVERS_STAGED_OK" -ForegroundColor Green
