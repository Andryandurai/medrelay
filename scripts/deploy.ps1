# Deploy to Google Cloud Run (plan Section 14.3). JWT_SECRET is generated here and never printed.
param(
    [string]$Project = "",
    [string]$Region = "asia-south1",
    [string]$Source = (Split-Path -Parent $PSScriptRoot)
)
$ErrorActionPreference = "Stop"
$gcloud = "C:\Users\Andry\AppData\Local\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd"
if (-not (Test-Path $gcloud)) { $gcloud = "gcloud" }
if ($Project) { & $gcloud config set project $Project | Out-Null }

$chars = [char[]]"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
$bytes = New-Object byte[] 64
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$jwt = -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })

& $gcloud run deploy medrelay --source $Source --region $Region --allow-unauthenticated `
    --port 8080 --memory 2Gi --cpu 2 --min-instances 1 --max-instances 1 --timeout 300 `
    --set-env-vars "DEMO_MODE=true,SIM_SEED=42,JWT_SECRET=$jwt,GEMINI_MODEL=gemini-flash-latest" --quiet
$url = & $gcloud run services describe medrelay --region $Region --format "value(status.url)"
Write-Host "Live URL: $url"
