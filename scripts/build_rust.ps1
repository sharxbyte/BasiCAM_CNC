# Builds the optional Rust accelerator (rust\basicam_rs).
#   .\scripts\build_rust.ps1          build and install it into the project's .venv
#   .\scripts\build_rust.ps1 -Wheel   only write dist\wheels\basicam_rs-<version>-*.whl
param([switch]$Wheel)
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$crate = Join-Path $root 'rust\basicam_rs'
$wheels = Join-Path $root 'dist\wheels'
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $found = Get-Command python -ErrorAction SilentlyContinue   # GitHub Actions has no .venv
    if ($null -eq $found) { throw 'Project virtual environment not found. Run: py -m venv .venv' }
    $python = $found.Source
}
$cargoBin = Join-Path $env:USERPROFILE '.cargo\bin'
if ($null -eq (Get-Command cargo -ErrorAction SilentlyContinue)) {
    if (-not (Test-Path -LiteralPath (Join-Path $cargoBin 'cargo.exe'))) {
        throw 'Rust is not installed. Get it from https://rustup.rs, then run this script again.'
    }
    $env:PATH = "$cargoBin;$env:PATH"
}

function Invoke-Python {
    # cargo and pip report progress on stderr, which Windows PowerShell 5.1 would turn into an error
    $ErrorActionPreference = 'Continue'
    & $python @args
    if ($LASTEXITCODE -ne 0) { throw "python $($args -join ' ') failed with exit code $LASTEXITCODE" }
}

Invoke-Python -m pip install --quiet --disable-pip-version-check 'maturin>=1.7,<2.0'
if (Test-Path -LiteralPath $wheels) { Get-ChildItem -LiteralPath $wheels -Filter 'basicam_rs-*win*.whl' | Remove-Item }
Invoke-Python -m maturin build --release --locked --manifest-path (Join-Path $crate 'Cargo.toml') --interpreter $python --out $wheels
$built = Get-ChildItem -LiteralPath $wheels -Filter 'basicam_rs-*win*.whl' | Select-Object -First 1
if ($null -eq $built) { throw "No wheel in $wheels" }
Write-Output "Wheel: $($built.FullName)"
if (-not $Wheel) {
    Invoke-Python -m pip install --quiet --disable-pip-version-check --force-reinstall --no-deps $built.FullName
    Push-Location $root
    try { Invoke-Python -c 'import basicam.accel as a; print(a.status_line())' } finally { Pop-Location }
}
