# Runs the bot + dashboard once, appending output to the shared bot log.
# Kept as a tiny child process so run_forever.ps1 can supervise and restart it.
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Python environment not found at $python. Create .venv and install requirements first."
}

$logDir = Join-Path $env:LOCALAPPDATA "THE FLUSSINATOR\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logFile = Join-Path $logDir "bot.log"

try {
    Set-Location $root
    # Windows PowerShell 5.1 treats redirected native stderr as a terminating
    # error when ErrorActionPreference is Stop; let the bot's logs flow instead.
    $ErrorActionPreference = "Continue"
    $cmdLine = '"' + $python + '" -X utf8 run.py >> "' + $logFile + '" 2>&1'
    & cmd.exe /d /c $cmdLine
    exit $LASTEXITCODE
} catch {
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $logFile -Value "[$stamp] bot_once failed: $($_.Exception.Message)" -Encoding utf8
    exit 1
}
