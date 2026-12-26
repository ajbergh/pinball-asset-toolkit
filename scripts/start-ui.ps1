<#
.SYNOPSIS
Starts the Pinball Asset Toolkit local UI on http://127.0.0.1:8000/ .

.DESCRIPTION
Chooses the first available entry point, from the repository root:
  1. dist\pinball-assets.exe            (when -FromExe is given; built by build-exe.ps1)
  2. .venv\Scripts\pinball-assets.exe   (editable install console script)
  3. .venv\Scripts\python.exe -m pinball_assets
The server binds to loopback only. Stop it with Ctrl+C.

.PARAMETER Port
Loopback port to listen on (default 8000).

.PARAMETER FromExe
Run the standalone dist\pinball-assets.exe instead of the virtual environment.

.PARAMETER OpenBrowser
Open the UI in the default browser once the server has had time to start.

.EXAMPLE
pwsh -File scripts\start-ui.ps1

.EXAMPLE
pwsh -File scripts\start-ui.ps1 -Port 8000 -FromExe -OpenBrowser
#>
[CmdletBinding()]
param(
    [int]$Port = 8000,
    [switch]$FromExe,
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"
if ($Port -lt 1 -or $Port -gt 65535) { throw "Port must be between 1 and 65535." }

$root = Split-Path -Parent $PSScriptRoot
$url = "http://127.0.0.1:$Port/"
$exe = Join-Path $root "dist\pinball-assets.exe"
$cliExe = Join-Path $root ".venv\Scripts\pinball-assets.exe"
$venvPython = Join-Path $root ".venv\Scripts\python.exe"

Push-Location $root
try {
    if ($OpenBrowser) {
        Start-Process -FilePath "pwsh" -WindowStyle Hidden -ArgumentList @(
            "-NoProfile", "-Command", "Start-Sleep -Seconds 2; Start-Process '$url'"
        )
    }
    Write-Host "Starting Pinball Asset Toolkit UI on $url  (Ctrl+C to stop)"
    if ($FromExe) {
        if (-not (Test-Path -LiteralPath $exe)) {
            throw "dist\pinball-assets.exe not found; run scripts\build-exe.ps1 first."
        }
        & $exe ui --port $Port
    } elseif (Test-Path -LiteralPath $cliExe) {
        & $cliExe ui --port $Port
    } elseif (Test-Path -LiteralPath $venvPython) {
        & $venvPython -m pinball_assets ui --port $Port
    } else {
        throw ("No virtual environment found at .venv and no dist\pinball-assets.exe. " +
               "Run scripts\build-exe.ps1 or: python -m venv .venv; " +
               ".\.venv\Scripts\python -m pip install -e .")
    }
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
