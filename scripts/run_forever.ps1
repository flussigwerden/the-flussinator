# Keeps THE FLUSSINATOR running while this PC is online.
#
# Supervises four things:
#   1. the Discord bot + FastAPI control room (restarted if it exits),
#   2. the local GenAi markov generator service (if installed under bin),
#   3. a Cloudflare quick tunnel that exposes the workspace over HTTPS,
#   4. a public status heartbeat (GitHub Gist) that the GitHub Pages overview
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
$generatorExe = Join-Path $binDir "genai_generator\genai_generator.exe"
$generatorOut = Join-Path $logDir "generator.log"
$generatorErr = Join-Path $logDir "generator.err.log"
$generatorKeeper = Join-Path $root "data\generator_keeper"
$generatorPort = if ($env:GENAI_GENERATOR_PORT) { $env:GENAI_GENERATOR_PORT } else { "3000" }
$generatorEnabled = (Test-Path $generatorExe) -and ("$env:FLUSSINATOR_GENERATOR".ToLowerInvariant() -ne "off")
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
$generatorProc = $null
$tunnelProc = $null
$tunnelUrl = $null
$botRetryAt = Get-Date
$generatorRetryAt = Get-Date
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

        if ($generatorEnabled) {
            if (-not $generatorProc -or $generatorProc.HasExited) {
                if ($generatorProc -and $generatorProc.HasExited) {
                    Write-SupervisorLog "generator service exited with code $($generatorProc.ExitCode)"
                }
                if ($now -ge $generatorRetryAt) {
                    try {
                        New-Item -ItemType Directory -Force -Path $generatorKeeper | Out-Null
                        Write-SupervisorLog "starting GenAi generator service on 127.0.0.1:$generatorPort"
                        # Start-Process inherits the environment: point the service at our
                        # opt-in corpus keeper folder and keep Redis optional/disabled.
                        $savedEnv = @{
                            PORT = $env:PORT
                            KEEPER_PATH = $env:KEEPER_PATH
                            MAX_ATTEMPTS = $env:MAX_ATTEMPTS
                            MAX_LINES = $env:MAX_LINES
                        }
                        try {
                            $env:PORT = $generatorPort
                            $env:KEEPER_PATH = $generatorKeeper
                            $env:MAX_ATTEMPTS = "8"
                            $env:MAX_LINES = "-1"
                            $generatorProc = Start-Process -FilePath $generatorExe `
                                -WorkingDirectory (Split-Path -Parent $generatorExe) `
                                -RedirectStandardOutput $generatorOut `
                                -RedirectStandardError $generatorErr `
                                -PassThru -WindowStyle Hidden
                        } finally {
                            foreach ($key in @("PORT", "KEEPER_PATH", "MAX_ATTEMPTS", "MAX_LINES")) {
                                if ($null -eq $savedEnv[$key]) {
                                    Remove-Item "Env:$key" -ErrorAction SilentlyContinue
                                } else {
                                    Set-Item "Env:$key" $savedEnv[$key]
                                }
                            }
                        }
                    } catch {
                        Write-SupervisorLog "generator service failed to start: $($_.Exception.Message)"
                    }
                    $generatorRetryAt = (Get-Date).AddSeconds(5)
                }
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
    Stop-ChildProcess $generatorProc
    Stop-ChildProcess $tunnelProc
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
