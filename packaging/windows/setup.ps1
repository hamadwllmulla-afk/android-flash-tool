# Android Flash Tool - Windows setup
# Checks Python + tkinter, then downloads Android platform-tools and Heimdall
# into the tools\ folder next to this script.

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location $PSScriptRoot

function Say($message) { Write-Host $message }

Say "Android Flash Tool - Windows setup"
Say "=================================="

# ---- Python with tkinter -------------------------------------------------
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
Say "Python: OK ($python)"

# ---- Android platform-tools (fastboot, adb) ------------------------------
New-Item -ItemType Directory -Force "tools" | Out-Null
if (Test-Path "tools\platform-tools\fastboot.exe") {
    Say "platform-tools: already installed"
} else {
    Say "platform-tools: downloading from Google..."
    $zip = Join-Path $env:TEMP "platform-tools.zip"
    Invoke-WebRequest "https://dl.google.com/android/repository/platform-tools-latest-windows.zip" -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath "tools" -Force
    Remove-Item $zip -Force
    Say "platform-tools: installed"
}

# ---- Heimdall (Samsung Download mode) ------------------------------------
if (Test-Path "tools\heimdall\heimdall.exe") {
    Say "Heimdall: already installed"
} else {
    Say "Heimdall: downloading..."
    $zip = Join-Path $env:TEMP "heimdall-win.zip"
    Invoke-WebRequest "https://bitbucket.org/benjamin_dobell/heimdall/downloads/heimdall-suite-1.4.0-win32.zip" -OutFile $zip
    $tmp = Join-Path $env:TEMP "heimdall-extract"
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $tmp -Force
    New-Item -ItemType Directory -Force "tools\heimdall" | Out-Null
    Copy-Item (Join-Path $tmp "Heimdall Suite\*") "tools\heimdall" -Recurse -Force
    Remove-Item $zip -Force
    Remove-Item $tmp -Recurse -Force
    Say "Heimdall: installed"
    Say "Note: Heimdall for Windows also needs the Microsoft Visual C++ 2012 redistributable."
    Say "      If Samsung Download mode says heimdall.exe cannot start, install it from:"
    Say "      https://www.microsoft.com/en-us/download/details.aspx?id=30679"
}

Say ""
Say "Setup complete."
Say "Start the tool with 'Android Flash.bat' or 'D2 Rescue.bat'."
