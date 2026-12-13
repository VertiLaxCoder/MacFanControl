# Launches Mac Fan Control elevated (UAC prompt).
# Run from PowerShell:   .\run.ps1
$ErrorActionPreference = "Stop"

$here   = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path $here "fancontrol.py"

# Prefer the venv Python if install.ps1 was run, otherwise fall back to system.
$venvPy = Join-Path $here ".venv\Scripts\pythonw.exe"
$venvPyConsole = Join-Path $here ".venv\Scripts\python.exe"

if (Test-Path $venvPy) {
    $python = $venvPy
} elseif (Test-Path $venvPyConsole) {
    $python = $venvPyConsole
} else {
    $python = $null
    foreach ($candidate in @("pyw", "py", "pythonw", "python")) {
        if (Get-Command $candidate -ErrorAction SilentlyContinue) {
            $python = (Get-Command $candidate).Source
            break
        }
    }
    if (-not $python) {
        Write-Error "Python not found. Install Python 3.10+ from https://www.python.org/, then run .\install.ps1."
        exit 1
    }
}

Start-Process -FilePath $python -ArgumentList @("`"$script`"") -Verb RunAs -WorkingDirectory $here
