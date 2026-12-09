# Local development (no Docker): venv + deps, seed if missing, API on :8000 and Vite on :5173.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
$py = Join-Path $backend ".venv\Scripts\python.exe"

if (-not (Test-Path (Join-Path $root ".env"))) { Copy-Item (Join-Path $root ".env.example") (Join-Path $root ".env") }

if (-not (Test-Path $py)) {
    Write-Host "Creating Python 3.11 venv..."
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        Push-Location $backend; uv venv .venv --python 3.11; uv pip install -r requirements.txt -r requirements-dev.txt --python $py; Pop-Location
    } else {
        py -3.11 -m venv (Join-Path $backend ".venv")
        & $py -m pip install -r (Join-Path $backend "requirements.txt") -r (Join-Path $backend "requirements-dev.txt")
    }
}

$seed = Join-Path $backend "data\seed.db"
if (-not (Test-Path $seed)) {
    Write-Host "Seeding (simulation + engine pipeline)..."
    Push-Location $backend; & $py -m app.db.seed_demo --out data/seed.db; Pop-Location
}
$work = Join-Path $backend "data\medrelay.db"
if (-not (Test-Path $work)) { Copy-Item $seed $work }

if (-not (Test-Path (Join-Path $frontend "node_modules"))) { Push-Location $frontend; npm ci; Pop-Location }

Write-Host "Starting API on http://127.0.0.1:8000 and web on http://localhost:5173"
Start-Process -FilePath $py -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" -WorkingDirectory $backend
Push-Location $frontend; npm run dev; Pop-Location
