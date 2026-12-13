# Builds MacFanControlInstaller.exe end-to-end.
#
#   1. Ensures a venv exists with build deps (pyinstaller, pillow, customtkinter)
#   2. Generates installer\app.ico (if missing)
#   3. Runs PyInstaller -> dist-build\MacFanControl\MacFanControl.exe
#   4. Locates Inno Setup (iscc.exe) and compiles
#      installer\installer.iss -> dist\installer\MacFanControlInstaller.exe
#
# Usage:
#   .\build_installer.ps1
#   .\build_installer.ps1 -Clean       # wipe build/ and dist/ first
#   .\build_installer.ps1 -SkipInno    # only build the .exe bundle, skip installer

param(
    [switch]$Clean,
    [switch]$SkipInno
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$bundleRoot = Join-Path $here "dist-build"
$bundleDir = Join-Path $bundleRoot "MacFanControl"
Set-Location $here

function Section($t) {
    Write-Host ""
    Write-Host "==> $t" -ForegroundColor Cyan
}

# ---------------------------------------------------------------- Python / venv

Section "Locating Python"
$systemPy = $null
foreach ($c in @("py", "python")) {
    if (Get-Command $c -ErrorAction SilentlyContinue) { $systemPy = $c; break }
}
if (-not $systemPy) {
    Write-Error "Python not found. Install Python 3.10+ from https://www.python.org/."
    exit 1
}
Write-Host "Using $systemPy"

$venv = Join-Path $here ".venv"
if (-not (Test-Path $venv)) {
    Section "Creating .venv"
    & $systemPy -m venv $venv
}

$py = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Error "venv python missing: $py"
    exit 1
}

Section "Installing build dependencies into .venv"
& $py -m pip install --upgrade --quiet pip
& $py -m pip install --upgrade --quiet -r requirements.txt
& $py -m pip install --upgrade --quiet pyinstaller pillow

# ----------------------------------------------------------- Stop any running app

Section "Stopping any running MacFanControl.exe"
$running = Get-Process -Name "MacFanControl" -ErrorAction SilentlyContinue
if ($running) {
    Write-Host "  killing $($running.Count) running instance(s)"
    $running | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
} else {
    Write-Host "  none running"
}

# ----------------------------------------------------------- Optional clean

if ($Clean) {
    Section "Cleaning previous build artifacts"
    foreach ($d in @("build", "dist-build", "dist")) {
        if (Test-Path $d) {
            Write-Host "  removing $d\"
            Remove-Item -Recurse -Force $d -ErrorAction SilentlyContinue
        }
    }
}

# ----------------------------------------------------------- Icon

if (-not (Test-Path "installer\app.ico")) {
    Section "Generating icon (installer\app.ico)"
    & $py make_icon.py
}

# ----------------------------------------------------------- PyInstaller

Section "Running PyInstaller (this can take a minute)"
if (Test-Path $bundleRoot) {
    Remove-Item -Recurse -Force $bundleRoot -ErrorAction SilentlyContinue
}
& $py -m PyInstaller --noconfirm --clean --distpath $bundleRoot MacFanControl.spec
if ($LASTEXITCODE -ne 0) { Write-Error "PyInstaller failed."; exit 1 }

$exe = Join-Path $bundleDir "MacFanControl.exe"
if (-not (Test-Path $exe)) {
    Write-Error "Expected $exe to be produced by PyInstaller, but it's missing."
    exit 1
}
$exeSizeMB = [math]::Round((Get-Item $exe).Length / 1MB, 2)
Write-Host "  built: $exe ($exeSizeMB MB)" -ForegroundColor Green

if ($SkipInno) {
    Write-Host ""
    Write-Host "Done (skipped Inno Setup). Bundle is at:" -ForegroundColor Green
    Write-Host "  dist-build\MacFanControl\" -ForegroundColor Yellow
    exit 0
}

# ----------------------------------------------------------- Inno Setup

Section "Locating Inno Setup (iscc.exe)"
$iscc = $null
$candidates = @(
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 5\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 5\ISCC.exe"
)
foreach ($c in $candidates) {
    if ($c -and (Test-Path $c)) { $iscc = $c; break }
}
if (-not $iscc) {
    $cmd = Get-Command iscc.exe -ErrorAction SilentlyContinue
    if ($cmd) { $iscc = $cmd.Source }
}
if (-not $iscc) {
    Write-Host ""
    Write-Host "Inno Setup is not installed." -ForegroundColor Yellow
    Write-Host "Install it once with either:" -ForegroundColor Yellow
    Write-Host "    winget install -e --id JRSoftware.InnoSetup" -ForegroundColor White
    Write-Host "  or download from https://jrsoftware.org/isdl.php" -ForegroundColor White
    Write-Host ""
    Write-Host "Then re-run .\build_installer.ps1." -ForegroundColor Yellow
    exit 1
}
Write-Host "  iscc: $iscc"

Section "Compiling installer (.iss -> .exe)"
$generatedIss = Join-Path $here "installer\installer.generated.iss"
$issText = Get-Content "installer\installer.iss" -Raw
$issText = $issText.Replace('Source: "..\dist\MacFanControl\*";', 'Source: "..\dist-build\MacFanControl\*";')
Set-Content -Path $generatedIss -Value $issText -Encoding UTF8
& $iscc $generatedIss
if ($LASTEXITCODE -ne 0) { Write-Error "Inno Setup compile failed."; exit 1 }

$installer = Join-Path $here "dist\installer\MacFanControlInstaller.exe"
if (-not (Test-Path $installer)) {
    Write-Error "Expected $installer to be produced, but it's missing."
    exit 1
}
$sizeMB = [math]::Round((Get-Item $installer).Length / 1MB, 2)

Write-Host ""
Write-Host "Build complete." -ForegroundColor Green
Write-Host "  Installer: $installer ($sizeMB MB)" -ForegroundColor Yellow
Write-Host ""
Write-Host "Double-click it to install Mac Fan Control."
