# One-shot installer: creates a venv and installs deps.
# Run from PowerShell:   .\install.ps1
$ErrorActionPreference = "Stop"

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here

$python = $null
foreach ($candidate in @("py", "python")) {
    if (Get-Command $candidate -ErrorAction SilentlyContinue) {
        $python = $candidate
        break
    }
}
if (-not $python) {
    Write-Error "Python not found. Install Python 3.10+ from https://www.python.org/."
    exit 1
}

if (-not (Test-Path ".venv")) {
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    & $python -m venv .venv
}

$venvPython = Join-Path $here ".venv\Scripts\python.exe"
Write-Host "Upgrading pip..." -ForegroundColor Cyan
& $venvPython -m pip install --upgrade pip | Out-Null

Write-Host "Installing dependencies..." -ForegroundColor Cyan
& $venvPython -m pip install -r requirements.txt

Write-Host ""
Write-Host "Done. Launch with:" -ForegroundColor Green
Write-Host "    .\run.ps1" -ForegroundColor Yellow
