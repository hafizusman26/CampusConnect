$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$virtualPython = Join-Path $projectRoot ".venv\Scripts\python.exe"

Set-Location $projectRoot

if (-not (Test-Path $virtualPython)) {
    python -m venv .venv
}

& $virtualPython -m pip install -r requirements.txt
& $virtualPython app.py
