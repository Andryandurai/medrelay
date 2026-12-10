# Full local quality gate (same steps as .github/workflows/ci.yml, plus the optional local E2E):
#   backend: ruff (lint and format check), mypy, bandit (medium+, application code), the full pytest suite;
#   frontend: ESLint, Prettier check, tsc, Vitest with the coverage gate, production build.
#   (CI also runs the backend suite under coverage in a parallel job.)
# Exits 0 only if every step passed; prints the failed steps otherwise.
# Usage: scripts\test.ps1 [-SkipFrontend] [-E2E]
#   -E2E runs the Playwright suite against the installed Microsoft Edge (local only; see e2e/README.md).
# Python: backend\.venv\Scripts\python.exe, or set $env:MEDRELAY_PYTHON (e.g. for a git worktree).
param([switch]$SkipFrontend, [switch]$E2E)
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$py = if ($env:MEDRELAY_PYTHON) { $env:MEDRELAY_PYTHON } else { Join-Path $backend ".venv\Scripts\python.exe" }
if (-not (Test-Path $py)) {
    Write-Host "Python not found at $py (run scripts\dev.ps1 once, or set MEDRELAY_PYTHON)" -ForegroundColor Red
    exit 2
}

$script:failed = @()
function Invoke-Step([string]$Name, [scriptblock]$Block) {
    Write-Host "`n=== $Name" -ForegroundColor Cyan
    $global:LASTEXITCODE = 0
    & $Block
    if ($LASTEXITCODE -ne 0) {
        $script:failed += $Name
        Write-Host "FAILED: $Name (exit $LASTEXITCODE)" -ForegroundColor Red
    }
}

Push-Location $backend
Invoke-Step "ruff" { & $py -m ruff check app }
Invoke-Step "ruff format" { & $py -m ruff format --check app }
Invoke-Step "mypy" { & $py -m mypy app }
Invoke-Step "bandit" { & $py -m bandit -ll -q -r app -x app/tests }
Invoke-Step "pytest" { & $py -m pytest app/tests -q -p no:cacheprovider -o addopts="" -rfEs }
Pop-Location

if (-not $SkipFrontend) {
    Push-Location (Join-Path $root "frontend")
    if (-not (Test-Path "node_modules")) { Invoke-Step "npm ci (frontend)" { npm ci } }
    Invoke-Step "eslint" { npm run lint }
    Invoke-Step "prettier" { npm run format:check }
    Invoke-Step "tsc" { npm run typecheck }
    Invoke-Step "vitest" { npx vitest run --coverage }
    Invoke-Step "build" { npm run build }
    Pop-Location
}

if ($E2E) {
    Push-Location (Join-Path $root "e2e")
    if (-not (Test-Path "node_modules")) { Invoke-Step "npm ci (e2e)" { npm ci } }
    Invoke-Step "playwright (Edge)" { npx playwright test }
    Pop-Location
}

if ($script:failed.Count -gt 0) {
    Write-Host "`nFAILED steps: $($script:failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "`nAll quality-gate steps passed." -ForegroundColor Green
exit 0
