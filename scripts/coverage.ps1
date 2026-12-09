# Backend branch coverage (backend/.coveragerc: branch = True, source = app, tests omitted).
# Runs the pytest suite under coverage.py, prints the per-module summary and writes backend/htmlcov/
# (coverage.py puts a "*" .gitignore inside htmlcov/, so the report is never committed; the data file
# lives in backend/tmp/, which the repo already ignores).
# Usage: scripts\coverage.ps1 [-Tests app/tests] [-NoHtml]
# Python: backend\.venv\Scripts\python.exe, or set $env:MEDRELAY_PYTHON (e.g. for a git worktree).
param([string]$Tests = "app/tests", [switch]$NoHtml)
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$py = if ($env:MEDRELAY_PYTHON) { $env:MEDRELAY_PYTHON } else { Join-Path $backend ".venv\Scripts\python.exe" }
if (-not (Test-Path $py)) {
    Write-Host "Python not found at $py (run scripts\dev.ps1 once, or set MEDRELAY_PYTHON)" -ForegroundColor Red
    exit 2
}

Push-Location $backend
New-Item -ItemType Directory -Force (Join-Path $backend "tmp") | Out-Null
# Absolute data-file path: robust whatever the working directory is when coverage saves.
$env:COVERAGE_FILE = Join-Path $backend "tmp\.coverage"
& $py -m pytest $Tests -q -p no:cacheprovider -o addopts="" -rfEs --cov --cov-config=.coveragerc --cov-report=
$testExit = $LASTEXITCODE
Write-Host "`n=== Coverage by module (lowest first; branch coverage included in Cover)" -ForegroundColor Cyan
& $py -m coverage report --rcfile=.coveragerc
if (-not $NoHtml) {
    & $py -m coverage html --rcfile=.coveragerc
    Write-Host "HTML report: $(Join-Path $backend 'htmlcov\index.html')"
}
Pop-Location
if ($testExit -ne 0) { Write-Host "Some tests failed (pytest exit $testExit): see above." -ForegroundColor Red }
exit $testExit
