# MedRelay security scans (docs/params/security.md). Runs every scan, prints each result and a summary.
#   1. bandit     static analysis of backend/app (application code is the gate; tests reported separately)
#   2. pip-audit  known vulnerabilities in the pinned backend/requirements.txt (needs network)
#   3. npm audit  production dependencies of frontend/ and e2e/ (needs network; reads package-lock.json)
#   4. secrets    credential patterns in the working tree AND the full git history (git log -p --all)
# Usage (from anywhere):  powershell -ExecutionPolicy Bypass -File scripts\security_scan.ps1 [-Python <python.exe>]
# Exit code 1 when a gate fails: a high-confidence secret, a bandit HIGH/MEDIUM finding in application code,
# a pip-audit vulnerability, or a high/critical npm advisory in production dependencies.
[CmdletBinding()]
param(
    [string]$Python = "",
    [string]$OutDir = ""
)

$ErrorActionPreference = "Continue"  # native tools report through exit codes / JSON
$Root = Split-Path -Parent $PSScriptRoot
if (-not $Python) {
    $Python = Join-Path $Root "backend\.venv\Scripts\python.exe"
    if (-not (Test-Path $Python)) { $Python = "python" }
}
if (-not $OutDir) { $OutDir = Join-Path ([System.IO.Path]::GetTempPath()) "medrelay-security-scan" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$summary = [System.Collections.Generic.List[object]]::new()
$failed = $false

function Add-Result([string]$Scan, [string]$Result, [bool]$Gate) {
    $summary.Add([pscustomobject]@{ Scan = $Scan; Result = $Result; Gate = $(if ($Gate) { "PASS" } else { "FAIL" }) })
    if (-not $Gate) { $script:failed = $true }
}

function Write-Section([string]$Title) { Write-Host ""; Write-Host "=== $Title ===" -ForegroundColor Cyan }

# ------------------------------------------------------------------ 1. bandit
Write-Section "bandit (backend/app)"
$banditJson = Join-Path $OutDir "bandit.json"
Remove-Item $banditJson -ErrorAction SilentlyContinue  # never read a stale report
Push-Location (Join-Path $Root "backend")
try {
    & $Python -m bandit -r app -f json -o $banditJson -q 2>$null | Out-Null
} finally { Pop-Location }
if (-not (Test-Path $banditJson)) {
    Write-Host "bandit produced no report (is it installed? backend/requirements-dev.txt)" -ForegroundColor Red
    $bandit = [pscustomobject]@{ results = @(); metrics = [pscustomobject]@{ _totals = [pscustomobject]@{ skipped_tests = 0 } } }
    Add-Result "bandit run" "no report" $false
} else {
    $bandit = Get-Content $banditJson -Raw | ConvertFrom-Json
}
$appIssues = @($bandit.results | Where-Object { $_.filename -notmatch '[\\/]tests[\\/]' })
$testIssues = @($bandit.results | Where-Object { $_.filename -match '[\\/]tests[\\/]' })
foreach ($i in $appIssues) {
    Write-Host ("{0} {1}/{2} {3}:{4} {5}" -f $i.test_id, $i.issue_severity, $i.issue_confidence,
        ($i.filename -replace '^.*?app[\\/]', 'app/'), $i.line_number, $i.issue_text)
}
# Findings reviewed by hand (test id + file): printed above, but not counted against the gate.
$BanditReviewed = @{
    "B701:app/engines/explain/render.py" = "Jinja2 renders PLAIN-TEXT explanations; the React UI shows them as text (no dangerouslySetInnerHTML anywhere), so HTML autoescape would only corrupt the text"
}
$reviewed = @($appIssues | Where-Object { $BanditReviewed.ContainsKey("$($_.test_id):" + ($_.filename -replace '^.*?app[\\/]', 'app/' -replace '\\', '/')) })
foreach ($r in $reviewed) { Write-Host ("reviewed {0} {1}: {2}" -f $r.test_id, $r.filename, $BanditReviewed["$($r.test_id):" + ($r.filename -replace '^.*?app[\\/]', 'app/' -replace '\\', '/')]) -ForegroundColor Yellow }
$bySev = $appIssues | Group-Object issue_severity | ForEach-Object { "$($_.Name)=$($_.Count)" }
$testByTest = $testIssues | Group-Object test_id | ForEach-Object { "$($_.Name)=$($_.Count)" }
$nosec = $bandit.metrics._totals.'skipped_tests'
Write-Host ("application code: {0} issue(s) [{1}]; tests: {2} issue(s) [{3}]; nosec-suppressed: {4}" -f `
    $appIssues.Count, ($bySev -join ", "), $testIssues.Count, ($testByTest -join ", "), $nosec)
$open = @($appIssues | Where-Object { $_.issue_severity -in @("HIGH", "MEDIUM") -and $reviewed -notcontains $_ })
Add-Result "bandit app code" ("{0} issue(s): {1}; {2} reviewed; {3} open HIGH/MEDIUM" -f $appIssues.Count, ($bySev -join ", "), $reviewed.Count, $open.Count) ($open.Count -eq 0)

# ------------------------------------------------------------------ 2. pip-audit
Write-Section "pip-audit (backend/requirements.txt)"
$pipJson = Join-Path $OutDir "pip-audit.json"
Remove-Item $pipJson -ErrorAction SilentlyContinue
& $Python -m pip_audit -r (Join-Path $Root "backend\requirements.txt") --no-deps --disable-pip `
    --progress-spinner off --format json --output $pipJson 2>$null | Out-Null
if (Test-Path $pipJson) {
    $pa = Get-Content $pipJson -Raw | ConvertFrom-Json
    $deps = @($pa.dependencies)
    $vulnDeps = @($deps | Where-Object { $_.vulns -and $_.vulns.Count -gt 0 })
    foreach ($d in $vulnDeps) {
        foreach ($v in $d.vulns) { Write-Host ("{0} {1}: {2} (fix: {3})" -f $d.name, $d.version, $v.id, ($v.fix_versions -join ", ")) }
    }
    $nVulns = ($vulnDeps | ForEach-Object { $_.vulns.Count } | Measure-Object -Sum).Sum
    if (-not $nVulns) { $nVulns = 0 }
    Write-Host ("{0} pinned packages audited; {1} known vulnerabilit(y/ies) in {2} package(s)" -f $deps.Count, $nVulns, $vulnDeps.Count)
    Add-Result "pip-audit" ("{0} packages, {1} vulns" -f $deps.Count, $nVulns) ($nVulns -eq 0)
} else {
    Write-Host "pip-audit produced no report (offline?)" -ForegroundColor Yellow
    Add-Result "pip-audit" "not run (no report; network needed)" $false
}

# ------------------------------------------------------------------ 3. npm audit
foreach ($proj in @("frontend", "e2e")) {
    Write-Section "npm audit --omit=dev ($proj)"
    $dir = Join-Path $Root $proj
    Push-Location $dir
    try {
        $raw = (& npm audit --omit=dev --json 2>$null) -join "`n"
        $rawAll = (& npm audit --json 2>$null) -join "`n"
    } finally { Pop-Location }
    try {
        $prod = ($raw | ConvertFrom-Json).metadata
        $all = ($rawAll | ConvertFrom-Json).metadata
        $pv = $prod.vulnerabilities
        $av = $all.vulnerabilities
        $prodLine = "prod deps {0}: critical={1} high={2} moderate={3} low={4}" -f $prod.dependencies.prod, $pv.critical, $pv.high, $pv.moderate, $pv.low
        $allLine = "incl. dev ({0} total): critical={1} high={2} moderate={3} low={4}" -f $all.dependencies.total, $av.critical, $av.high, $av.moderate, $av.low
        Write-Host $prodLine
        Write-Host $allLine
        Add-Result "npm audit $proj" "$prodLine; $allLine" (($pv.critical + $pv.high) -eq 0)
    } catch {
        Write-Host "npm audit failed for $proj (offline?)" -ForegroundColor Yellow
        Add-Result "npm audit $proj" "not run" $false
    }
}

# ------------------------------------------------------------------ 4. secrets
Write-Section "secrets: working tree + full git history"
# Provider token formats (high confidence) and generic assignments (need a human look; known public values
# are listed in $Allow with the reason they are public).
$High = [ordered]@{
    "google_api_key"   = 'AIza[0-9A-Za-z_\-]{35}'
    "private_key"      = '-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY'
    "github_token"     = '\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|github_pat_[A-Za-z0-9_]{60,}'
    "aws_access_key"   = '\b(?:AKIA|ASIA)[0-9A-Z]{16}\b'
    "slack_token"      = '\bxox[abprs]-[A-Za-z0-9-]{10,}'
    "openai_style_key" = '\bsk-(?:proj-)?[A-Za-z0-9_\-]{32,}'
    "anthropic_key"    = '\bsk-ant-[A-Za-z0-9_\-]{20,}'
}
$Generic = '(?i)\b[\w-]*(?:api[_-]?key|secret|token|passw(?:or)?d|pwd)[\w-]*\b["'']?\s*[:=]\s*["'']([^"''\s]{6,})["'']'
$Allow = @{
    "Demo@12345"                         = "published demo password (DEMO_MODE only; shown on the login page)"
    "dev-only-insecure-secret-change-me" = "public placeholder; replaced by a random secret at startup"
    "change-me-to-64-random-characters"  = ".env.example placeholder"
}
$highRx = $High.GetEnumerator() | ForEach-Object { [pscustomobject]@{ Name = $_.Key; Rx = [regex]::new($_.Value) } }
$genRx = [regex]::new($Generic)
$treeHigh = [System.Collections.Generic.List[string]]::new()
$treeGeneric = @{}

Push-Location $Root
try {
    $files = @(git ls-files) + @(git ls-files --others --exclude-standard)
    foreach ($rel in $files) {
        $path = Join-Path $Root $rel
        if (-not (Test-Path $path -PathType Leaf)) { continue }
        if ($rel -match '\.(png|jpe?g|gif|pdf|db|woff2?|ico|lock)$' -or $rel -match 'package-lock\.json$') { continue }
        $scanner = $rel -in @("scripts/security_scan.ps1", "backend/app/tests/params_security/test_no_secrets_in_tree.py")
        $text = [System.IO.File]::ReadAllText($path)
        foreach ($h in $highRx) {
            foreach ($m in $h.Rx.Matches($text)) { $treeHigh.Add("$rel : $($h.Name) ($($m.Value.Substring(0, [Math]::Min(6, $m.Value.Length)))...)") }
        }
        if ($scanner) { continue }  # the scanners' own pattern strings are not credentials
        foreach ($m in $genRx.Matches($text)) {
            $val = $m.Groups[1].Value
            if (-not $treeGeneric.ContainsKey($val)) { $treeGeneric[$val] = [System.Collections.Generic.List[string]]::new() }
            $treeGeneric[$val].Add($rel)
        }
    }
    $histHigh = [System.Collections.Generic.List[string]]::new()
    $histGeneric = @{}
    $commit = ""
    $nCommits = @(git rev-list --all).Count
    foreach ($line in (git log -p --all --no-color --no-ext-diff)) {
        if ($line.StartsWith("commit ")) { $commit = $line.Substring(7, 10); continue }
        if (-not $line.StartsWith("+") -or $line.StartsWith("+++")) { continue }
        foreach ($h in $highRx) {
            foreach ($m in $h.Rx.Matches($line)) { $histHigh.Add("$commit : $($h.Name) ($($m.Value.Substring(0, [Math]::Min(6, $m.Value.Length)))...)") }
        }
        foreach ($m in $genRx.Matches($line)) {
            $val = $m.Groups[1].Value
            if (-not $histGeneric.ContainsKey($val)) { $histGeneric[$val] = 0 }
            $histGeneric[$val]++
        }
    }
} finally { Pop-Location }

Write-Host ("working tree: {0} file(s) scanned; high-confidence matches: {1}" -f $files.Count, $treeHigh.Count)
$treeHigh | ForEach-Object { Write-Host "  HIGH $_" -ForegroundColor Red }
Write-Host ("git history: {0} commit(s), every added line scanned; high-confidence matches: {1}" -f $nCommits, $histHigh.Count)
$histHigh | ForEach-Object { Write-Host "  HIGH $_" -ForegroundColor Red }

$unknownTree = @($treeGeneric.Keys | Where-Object { -not $Allow.ContainsKey($_) })
$unknownHist = @($histGeneric.Keys | Where-Object { -not $Allow.ContainsKey($_) })
Write-Host ("generic key/token/password assignments: tree {0} distinct value(s), history {1}; allow-listed public values:" -f `
    $treeGeneric.Count, $histGeneric.Count)
foreach ($k in $Allow.Keys) {
    if ($treeGeneric.ContainsKey($k) -or $histGeneric.ContainsKey($k)) { Write-Host "  allowed '$k' - $($Allow[$k])" }
}
Write-Host "  other values to review by eye (test fixtures, enum names, placeholders):"
foreach ($k in ($unknownTree + $unknownHist | Sort-Object -Unique)) {
    $where = if ($treeGeneric.ContainsKey($k)) { ($treeGeneric[$k] | Sort-Object -Unique | Select-Object -First 3) -join ", " } else { "history only" }
    $masked = $k.Substring(0, [Math]::Min(3, $k.Length)) + "***(" + $k.Length + " chars)"  # never print a full value
    Write-Host ("    {0}  <- {1}" -f $masked, $where)
}
Add-Result "secrets: working tree" ("{0} high-confidence; {1} generic value(s) for review" -f $treeHigh.Count, $unknownTree.Count) ($treeHigh.Count -eq 0)
Add-Result "secrets: git history" ("{0} commits; {1} high-confidence; {2} generic value(s) for review" -f $nCommits, $histHigh.Count, $unknownHist.Count) ($histHigh.Count -eq 0)

# ------------------------------------------------------------------ summary
Write-Section "summary"
$summary | Format-Table -AutoSize -Wrap | Out-String -Width 220 | Write-Host
Write-Host "reports: $OutDir"
if ($failed) { exit 1 } else { exit 0 }
