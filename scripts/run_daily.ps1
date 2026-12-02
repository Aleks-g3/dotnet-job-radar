# Codzienny przebieg radaru. Uruchamiany przez Harmonogram zadań Windows.
# Logi: data/logs/radar-YYYY-MM-DD.log
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Brak środowiska .venv w $root. Utwórz je: python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt"
}
$logDir = Join-Path $root "data\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir ("radar-{0}.log" -f (Get-Date -Format "yyyy-MM-dd"))
$env:PYTHONIOENCODING = "utf-8"
Set-Location $root
& $python main.py scan *>> $log
exit $LASTEXITCODE
