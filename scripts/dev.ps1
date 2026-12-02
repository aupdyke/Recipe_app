# PIXELFRAME development launcher (Windows PowerShell).
# Starts the FastAPI backend (simulator mode) and the Vite dev server.
#   .\scripts\dev.ps1            # backend :8000 + frontend :5173
#   .\scripts\dev.ps1 -Window    # also open the Tk simulator window
param([switch]$Window)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root "backend\.venv"
$python = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path $python)) {
    Write-Host "Creating Python virtual environment..."
    python -m venv $venv
    & $python -m pip install --upgrade pip
    & $python -m pip install -r (Join-Path $root "backend\requirements-dev.txt")
}
if (-not (Test-Path (Join-Path $root "frontend\node_modules"))) {
    Write-Host "Installing frontend dependencies..."
    Push-Location (Join-Path $root "frontend"); npm install; Pop-Location
}

$env:PIXELFRAME_DISPLAY_DRIVER = "simulator"
if ($Window) { $env:PIXELFRAME_SIMULATOR_WINDOW = "true" }

$backend = Start-Process -FilePath $python -ArgumentList "-m", "pixelframe" `
    -WorkingDirectory (Join-Path $root "backend") -PassThru -NoNewWindow
try {
    Push-Location (Join-Path $root "frontend")
    Write-Host "`nDashboard: http://localhost:5173   API docs: http://localhost:8000/docs`n"
    npm run dev
}
finally {
    Pop-Location
    if (-not $backend.HasExited) { Stop-Process -Id $backend.Id -Force }
}
