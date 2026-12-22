param(
    [switch]$Headless,
    [switch]$NoTray,
    [int]$Port = 18765
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Error "Virtual environment not found at $VenvPython. Run uv venv + uv pip install first."
    exit 1
}

$env:PYTHONPATH = Join-Path $ProjectRoot "src"
$ArgsList = @("-m", "localvoice_pc.app", "--port", "$Port")
if ($Headless) { $ArgsList += "--headless" }
if ($NoTray) { $ArgsList += "--no-tray" }

Write-Host "Starting LocalVoice PC at http://127.0.0.1:$Port ..." -ForegroundColor Cyan
& $VenvPython @ArgsList
exit $LASTEXITCODE
