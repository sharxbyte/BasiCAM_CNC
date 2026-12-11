# Builds dist\BasiCAM CNC\ (one folder) with Nuitka; pass -Zip for an archive, -Diagnostic for a console, -Installer for the
# setup program with the Rust expansion (needs Rust and Inno Setup 6.3 or newer).
param([switch]$Zip, [switch]$Diagnostic, [switch]$Installer)
$ErrorActionPreference = 'Stop'

$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw "Project virtual environment not found. Run: py -m venv .venv"
}

$arguments = @((Join-Path $PSScriptRoot 'build_nuitka.py'))
if ($Zip) { $arguments += '--zip' }
if ($Diagnostic) { $arguments += '--diagnostic' }
& $python @arguments
if ($LASTEXITCODE -ne 0) {
    throw "Nuitka build failed with exit code $LASTEXITCODE"
}
if ($Installer) {
    & (Join-Path $PSScriptRoot 'scripts\build_rust.ps1') -Wheel
    & $python (Join-Path $PSScriptRoot 'packaging\build_packages.py') installer
    if ($LASTEXITCODE -ne 0) {
        throw "The installer was not built (exit code $LASTEXITCODE)"
    }
}
