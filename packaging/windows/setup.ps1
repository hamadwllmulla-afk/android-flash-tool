# Android Flash Tool - Windows setup (run from source)
# Checks Python + tkinter, then downloads platform-tools and Heimdall.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "Android Flash Tool - Windows setup"
Write-Host "=================================="

$python = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 -c "import tkinter" 2>$null
    if ($LASTEXITCODE -eq 0) { $python = "py -3" }
}
if (-not $python -and (Get-Command python -ErrorAction SilentlyContinue)) {
    & python -c "import tkinter" 2>$null
    if ($LASTEXITCODE -eq 0) { $python = "python" }
}
if (-not $python) {
    Write-Host "Python 3 with tkinter was not found." -ForegroundColor Yellow
    Write-Host "Install it from https://www.python.org/downloads/windows/"
    Write-Host "Tick 'Add python.exe to PATH' during the install, then run setup.bat again."
    exit 1
}
Write-Host "Python: OK ($python)"

& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "setup-tools.ps1")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host ""
Write-Host "Start the tool with 'Android Flash.bat' or 'D2 Rescue.bat'."
