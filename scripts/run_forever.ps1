# Keeps THE FLUSSINATOR running and restarts it if the process exits.
# Started by the Windows scheduled task installed by install_autostart.ps1.
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Python environment not found at $python. Create .venv and install requirements first."
}

$logDir = Join-Path $env:LOCALAPPDATA "THE FLUSSINATOR\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logFile = Join-Path $logDir "bot.log"
$stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

# Single instance per user session.
$createdNew = $false
$mutex = New-Object System.Threading.Mutex($true, "Local\THE_FLUSSINATOR_RUNNER", [ref]$createdNew)
if (-not $createdNew) {
    exit 0
}

try {
    Set-Location $root
    # Windows PowerShell 5.1 treats redirected native stderr as a terminating
    # error when ErrorActionPreference is Stop; let the bot's logs flow instead.
    $ErrorActionPreference = "Continue"
    while ($true) {
        $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
        Add-Content -Path $logFile -Value "[$stamp] starting THE FLUSSINATOR" -Encoding utf8
        $cmdLine = '"' + $python + '" -X utf8 run.py >> "' + $logFile + '" 2>&1'
        & cmd.exe /d /c $cmdLine
        $code = $LASTEXITCODE
        $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
        Add-Content -Path $logFile -Value "[$stamp] process exited with code $code; restarting in 5 seconds" -Encoding utf8
        Start-Sleep -Seconds 5
    }
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
