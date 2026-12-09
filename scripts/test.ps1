# Full quality gate: backend tests + ruff, frontend build + vitest.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Push-Location (Join-Path $root "backend")
.venv\Scripts\python.exe -m pytest app/tests -q
.venv\Scripts\python.exe -m ruff check app
Pop-Location
Push-Location (Join-Path $root "frontend")
npm run build
npx vitest run
Pop-Location
