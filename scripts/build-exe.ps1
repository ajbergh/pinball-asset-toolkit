<#
.SYNOPSIS
Builds a standalone Windows executable for the toolkit: dist\pinball-assets.exe

.DESCRIPTION
Creates the virtual environment when it is missing, installs the package with the
"exe" extra (PyInstaller), bundles the read-only resources the code reads (data\ and
schemas\) into a single-file console executable and smoke-tests the result.

.PARAMETER Python
Interpreter used to create the virtual environment when it does not exist.

.PARAMETER Venv
Virtual environment folder, relative to the repository root (default .venv).

.PARAMETER OutputDir
Folder for pinball-assets.exe (default dist).

.PARAMETER Clean
Remove previous PyInstaller work files and the existing executable first.

.PARAMETER SkipInstall
Skip pip install, assuming the environment already has the exe extra.

.EXAMPLE
pwsh -File scripts\build-exe.ps1 -Clean

.EXAMPLE
pwsh -File scripts\build-exe.ps1
#>
[CmdletBinding()]
param(
    [string]$Python = "python",
    [string]$Venv = ".venv",
    [string]$OutputDir = "dist",
    [switch]$Clean,
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $venvPath = Join-Path $root $Venv
    $venvPython = Join-Path $venvPath "Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $venvPython)) {
        Write-Host "Creating virtual environment at $Venv ..."
        & $Python -m venv $venvPath
        if ($LASTEXITCODE -ne 0) { throw "Failed to create virtual environment using '$Python'." }
    }

    if (-not $SkipInstall) {
        Write-Host "Installing package with the exe extra ..."
        & $venvPython -m pip install --quiet --disable-pip-version-check -e ".[exe]"
        if ($LASTEXITCODE -ne 0) { throw 'pip install -e ".[exe]" failed.' }
    }

    $work = Join-Path $root "build\pyinstaller"
    $dist = Join-Path $root $OutputDir
    $exe = Join-Path $dist "pinball-assets.exe"
    if ($Clean) {
        foreach ($target in @($work, $exe)) {
            if (Test-Path -LiteralPath $target) {
                Remove-Item -LiteralPath $target -Recurse -Force
            }
        }
    }

    Write-Host "Building $exe ..."
    # Source paths are absolute: PyInstaller resolves relative --add-data and --paths
    # entries against the spec folder once --specpath is set.
    & $venvPython -m PyInstaller `
        --noconfirm --clean --onefile --console `
        --name "pinball-assets" `
        --paths (Join-Path $root "src") `
        --workpath $work --specpath $work --distpath $dist `
        --add-data ((Join-Path $root "schemas") + ";schemas") `
        --add-data ((Join-Path $root "data") + ";data") `
        (Join-Path $root "src\pinball_assets\__main__.py")
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
    if (-not (Test-Path -LiteralPath $exe)) { throw "Expected executable was not produced: $exe" }

    Write-Host "Smoke-testing the built executable ..."
    & $exe --help | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "pinball-assets.exe --help failed." }
    $info = (& $exe info) | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw "pinball-assets.exe info failed." }
    if (-not $info.frozen) { throw "info did not report a frozen build." }
    if (-not $info.vpmu_snapshot.machines) { throw "bundled VPMU machine snapshot is missing." }
    if (@($info.schemas).Count -lt 2) { throw "bundled JSON schemas are missing." }

    $sizeMb = [math]::Round((Get-Item -LiteralPath $exe).Length / 1MB, 1)
    Write-Host ""
    Write-Host "Built $exe ($sizeMb MB)"
    Write-Host ("  frozen={0}  vpmu_machines={1}  sets={2}  schemas={3}" -f `
        $info.frozen, $info.vpmu_snapshot.machines, $info.vpmu_snapshot.sets, `
        (@($info.schemas) -join ", "))
    Write-Host "Run:  `"$exe`" --help"
    Write-Host "UI :  `"$exe`" ui --port 8000   (or pwsh -File scripts\start-ui.ps1 -FromExe)"
} finally {
    Pop-Location
}
