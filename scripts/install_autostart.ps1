# Registers THE FLUSSINATOR to start at logon and restart if it exits.
# Run from PowerShell:  powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$runner = Join-Path $root "scripts\run_forever.ps1"
$taskName = "THE FLUSSINATOR"

if (-not (Test-Path $runner)) {
    throw "Runner script not found: $runner"
}

$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`"" `
    -WorkingDirectory $root

$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
# Re-check every five minutes so a dropped runner (sleep, logoff, killed
# process) comes back without waiting for the next logon. When the runner is
# already alive, MultipleInstances=IgnoreNew makes this a harmless no-op.
$watchdog = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew

$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger @($trigger, $watchdog) `
    -Settings $settings `
    -Principal $principal `
    -Description "Starts THE FLUSSINATOR Discord bot and control room automatically and keeps it running." `
    -Force | Out-Null

Write-Host "Installed scheduled task '$taskName'. Start it now with:  Start-ScheduledTask -TaskName '$taskName'"
