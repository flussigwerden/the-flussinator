# Keeps THE FLUSSINATOR running while this PC is online.
#
# Supervises three things:
#   1. the Discord bot + FastAPI control room (restarted if it exits),
#   2. a Cloudflare quick tunnel that exposes the workspace over HTTPS,
#   3. a public status heartbeat (GitHub Gist) that the GitHub Pages overview
#      polls and verifies against /api/health before showing "Online".
#
# Started by the Windows scheduled task installed by install_autostart.ps1.
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Python environment not found at $python. Create .venv and install requirements first."
}

$logDir = Join-Path $env:LOCALAPPDATA "THE FLUSSINATOR\logs"
$binDir = Join-Path $env:LOCALAPPDATA "THE FLUSSINATOR\bin"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
New-Item -ItemType Directory -Force -Path $binDir | Out-Null

$botOnce = Join-Path $PSScriptRoot "bot_once.ps1"
$supervisorLog = Join-Path $logDir "supervisor.log"
$tunnelLog = Join-Path $logDir "tunnel.log"
$statusFile = Join-Path $logDir "status.json"
$cloudflared = Join-Path $binDir "cloudflared.exe"
$gistId = "844fd9ed8f634ac9660be315e878f07f"
$port = if ($env:KESTREL_PORT) { $env:KESTREL_PORT } else { "8000" }
$tunnelEnabled = $true
if ("$env:FLUSSINATOR_TUNNEL".ToLowerInvariant() -eq "off") { $tunnelEnabled = $false }

function Write-SupervisorLog {
    param([string]$Message)
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    try {
        Add-Content -Path $supervisorLog -Value "[$stamp] $Message" -Encoding utf8
    } catch {
        # Logging must never take the runner down.
    }
}

function Resolve-Gh {
    $candidates = @(
        "C:\Program Files\GitHub CLI\gh.exe",
        "$env:LOCALAPPDATA\Programs\GitHub CLI\gh.exe"
    )
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) { return $candidate }
    }
    $command = Get-Command gh -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) { return $command.Source }
    return $null
}

$gh = Resolve-Gh
if (-not $gh) {
    Write-SupervisorLog "gh CLI not found; tunnel URL will not be published to the status heartbeat"
}

# Single instance per user session.
$createdNew = $false
$mutex = New-Object System.Threading.Mutex($true, "Local\THE_FLUSSINATOR_RUNNER", [ref]$createdNew)
if (-not $createdNew) {
    exit 0
}

$botProc = $null
$tunnelProc = $null
$tunnelUrl = $null
$botRetryAt = Get-Date
$tunnelRetryAt = Get-Date
$nextHeartbeat = Get-Date

function Stop-ChildProcess {
    param($Process)
    if ($Process -and -not $Process.HasExited) {
        try {
            & taskkill.exe /PID $Process.Id /T /F 2>&1 | Out-Null
        } catch {
            try { Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue } catch {}
        }
    }
}

function Get-LocalHealth {
    try {
        return Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/health" -TimeoutSec 3 -ErrorAction Stop
    } catch {
        return $null
    }
}

function Publish-WorkspaceStatus {
    $health = Get-LocalHealth
    $mode = "unreachable"
    $connected = $false
    $healthy = $false
    if ($health) {
        $mode = [string]$health.mode
        $connected = [bool]$health.connected
        $healthy = ([string]$health.status -eq "ok")
    }
    $online = $healthy -and $connected -and ($mode -eq "live") -and (-not [string]::IsNullOrWhiteSpace($tunnelUrl))
    $status = "offline"
    if ($online) { $status = "online" }
    $workspaceUrl = $null
    if ($tunnelUrl) { $workspaceUrl = $tunnelUrl }
    $payload = ([ordered]@{
        status = $status
        workspace_url = $workspaceUrl
        updated_at = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        mode = $mode
        connected = $connected
        version = "1.0.0"
    }) | ConvertTo-Json -Compress
    try {
        Set-Content -Path $statusFile -Value $payload -Encoding ascii -ErrorAction Stop
    } catch {
        Write-SupervisorLog "could not write local status file: $($_.Exception.Message)"
    }
    if ($gh) {
        try {
            $editOutput = & $gh gist edit $gistId --filename status.json $statusFile 2>&1
            if ($LASTEXITCODE -ne 0) {
                Write-SupervisorLog ("heartbeat publish failed: " + (($editOutput | Out-String).Trim()))
            }
        } catch {
            Write-SupervisorLog "heartbeat publish failed: $($_.Exception.Message)"
        }
    }
    Write-SupervisorLog "status=$status mode=$mode connected=$connected url=$workspaceUrl"
}

try {
    while ($true) {
        $now = Get-Date

        if (-not $botProc -or $botProc.HasExited) {
            if ($botProc -and $botProc.HasExited) {
                Write-SupervisorLog "bot exited with code $($botProc.ExitCode)"
            }
            if ($now -ge $botRetryAt) {
                Write-SupervisorLog "starting THE FLUSSINATOR"
                $botProc = Start-Process -FilePath "powershell.exe" `
                    -ArgumentList @(
                        "-NoProfile", "-WindowStyle", "Hidden",
                        "-ExecutionPolicy", "Bypass",
                        "-File", ('"' + $botOnce + '"')
                    ) `
                    -WorkingDirectory $root -PassThru
                $botRetryAt = (Get-Date).AddSeconds(5)
            }
        }

        if ($tunnelEnabled) {
            if (-not $tunnelProc -or $tunnelProc.HasExited) {
                if ($tunnelProc -and $tunnelProc.HasExited) {
                    Write-SupervisorLog "tunnel exited with code $($tunnelProc.ExitCode)"
                }
                if ($now -ge $tunnelRetryAt) {
                    if (-not (Test-Path $cloudflared)) {
                        Write-SupervisorLog "downloading cloudflared"
                        try {
                            Invoke-WebRequest -UseBasicParsing -TimeoutSec 180 `
                                -Uri "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" `
                                -OutFile $cloudflared -ErrorAction Stop
                        } catch {
                            Write-SupervisorLog "cloudflared download failed: $($_.Exception.Message)"
                        }
                    }
                    if (Test-Path $cloudflared) {
                        Remove-Item $tunnelLog -ErrorAction SilentlyContinue
                        $tunnelUrl = $null
                        Write-SupervisorLog "starting Cloudflare quick tunnel"
                        $tunnelProc = Start-Process -FilePath $cloudflared `
                            -ArgumentList @(
                                "tunnel", "--url", "http://127.0.0.1:$port",
                                "--no-autoupdate",
                                "--logfile", ('"' + $tunnelLog + '"'),
                                "--loglevel", "info"
                            ) `
                            -PassThru -WindowStyle Hidden
                        $tunnelRetryAt = (Get-Date).AddSeconds(5)
                    } else {
                        $tunnelRetryAt = (Get-Date).AddSeconds(60)
                    }
                }
            } elseif (-not $tunnelUrl -and (Test-Path $tunnelLog)) {
                $text = Get-Content -Path $tunnelLog -Raw -ErrorAction SilentlyContinue
                if ($text) {
                    $match = [regex]::Match($text, 'https://[a-z0-9-]+\.trycloudflare\.com')
                    if ($match.Success) {
                        $tunnelUrl = $match.Value
                        Write-SupervisorLog "tunnel ready at $tunnelUrl"
                        $nextHeartbeat = Get-Date
                    }
                }
            }
        }

        if ((Get-Date) -ge $nextHeartbeat) {
            Publish-WorkspaceStatus
            $nextHeartbeat = (Get-Date).AddSeconds(45)
        }

        Start-Sleep -Seconds 4
    }
} finally {
    Write-SupervisorLog "runner stopping; cleaning up child processes"
    Stop-ChildProcess $botProc
    Stop-ChildProcess $tunnelProc
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
