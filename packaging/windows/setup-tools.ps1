# Download Android platform-tools and Heimdall into tools\ next to this script.
# Used by both setup.bat (source) and setup-tools.bat (exe bundle). No Python needed.

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location $PSScriptRoot

function Say($message) { Write-Host $message }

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
Say "Tools are ready in the tools folder."
