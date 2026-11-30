# Deploy PAYOTO (API + built UI + Advisor chatbot) to Azure App Service (Linux, Python 3.12).
#   .\tools\deploy-azure.ps1 -Name <your-app>   # first time: creates group, plan and app, then deploys
#   .\tools\deploy-azure.ps1 -Name <your-app>   # later: redeploy code to the same app
# Without -Name it uses the name saved from the last run, or makes payoto-<4 digits>.
# Needs: Azure CLI logged in (az login), Node for the UI build. Settings come from the repo-root .env
# and go to the app's settings, never into the zip. Prints the app URL and the demo unlock link.
param(
  [string]$Name = "",
  [string]$ResourceGroup = "payoto-rg",
  [string]$Location = "westeurope",  # any region where your subscription has quota
  [string]$Sku = "B1",
  [switch]$Mock,     # run the hosted app without the BoC/Jinius sandboxes
  [switch]$OpenDemo  # anyone with the URL can log in, no access key (PAYOTO_OPEN_DEMO=1). Stays set until removed.
)
$ErrorActionPreference = "Stop"
$az = (Get-Command az -ErrorAction SilentlyContinue).Source
if (-not $az) { $az = "C:\Program Files\Microsoft SDKs\Azure\CLI2\wbin\az.cmd" }
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$work = Join-Path ([IO.Path]::GetTempPath()) "payoto-deploy"
$keysFile = Join-Path $root "backend\payoto-azure-keys.local"  # git-ignored (*-keys.local)

function Read-KeyValues([string]$path) {
  $out = [ordered]@{}
  if (-not (Test-Path $path)) { return $out }
  foreach ($line in Get-Content $path) {
    $t = $line.Trim()
    if (-not $t -or $t.StartsWith("#") -or -not $t.Contains("=")) { continue }
    $i = $t.IndexOf("=")
    $out[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Split("#")[0].Trim()
  }
  return $out
}
function New-Key([int]$size) {
  $b = New-Object byte[] $size
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
  return [Convert]::ToBase64String($b).Replace("+", "-").Replace("/", "_").TrimEnd("=")
}

# 1. Build the UI
Push-Location (Join-Path $root "frontend")
try { if (-not (Test-Path node_modules)) { npm install --no-audit --no-fund }; npm run build } finally { Pop-Location }

# 2. Package: requirements.txt at the root (Oryx installs it), backend code, built UI
if (Test-Path $work) { Remove-Item $work -Recurse -Force }
New-Item -ItemType Directory -Force "$work\pkg\backend", "$work\pkg\frontend" | Out-Null
Copy-Item (Join-Path $root "backend\requirements.txt") "$work\pkg\requirements.txt"
Copy-Item (Join-Path $root "backend\app") "$work\pkg\backend\app" -Recurse
Copy-Item (Join-Path $root "backend\fixtures") "$work\pkg\backend\fixtures" -Recurse
Copy-Item (Join-Path $root "frontend\dist") "$work\pkg\frontend\dist" -Recurse
# decisioning/v2_score.py loads a model and the feature code from <root>/payoto_ml. No trained model is
# published in this repository: the models folder is copied only if you added one.
New-Item -ItemType Directory -Force "$work\pkg\payoto_ml" | Out-Null
Copy-Item (Join-Path $root "payoto_ml\*.py") "$work\pkg\payoto_ml\"
$models = Join-Path $root "payoto_ml\models\public"
if (Test-Path $models) {
  New-Item -ItemType Directory -Force "$work\pkg\payoto_ml\models" | Out-Null
  Copy-Item $models "$work\pkg\payoto_ml\models\public" -Recurse
}
Get-ChildItem "$work\pkg" -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
$zip = "$work\payoto.zip"
# Zip with forward-slash entry names (Compress-Archive in Windows PowerShell writes backslashes,
# which Linux unpacks as odd file names).
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
$archive = [IO.Compression.ZipFile]::Open($zip, "Create")
try {
  $base = (Resolve-Path "$work\pkg").Path.TrimEnd("\") + "\"
  foreach ($f in Get-ChildItem "$work\pkg" -Recurse -File) {
    $entry = $f.FullName.Substring($base.Length).Replace("\", "/")
    [IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $f.FullName, $entry) | Out-Null
  }
} finally { $archive.Dispose() }

# 3. Settings: .env + stable signing/demo keys (made once, kept in backend\payoto-azure-keys.local)
$settings = Read-KeyValues (Join-Path $root ".env")
$saved = Read-KeyValues $keysFile
foreach ($k in @{ PAYOTO_SECRET_KEY = 32; PAYOTO_DEMO_ACCESS_KEY = 18 }.GetEnumerator()) {
  if (-not $saved[$k.Key]) { $saved[$k.Key] = New-Key $k.Value }
  $settings[$k.Key] = $saved[$k.Key]
}
if (-not $Name) { $Name = $saved["AZURE_APP_NAME"] }
if (-not $Name) { $Name = "payoto-" + (Get-Random -Minimum 1000 -Maximum 9999) }
$saved["AZURE_APP_NAME"] = $Name
Set-Content -Path $keysFile -Value ($saved.Keys | ForEach-Object { "$_=$($saved[$_])" }) -Encoding ascii
if ($Mock) { $settings["BOC_MODE"] = "mock"; $settings["JINIUS_MODE"] = "mock" }
if ($OpenDemo) { $settings["PAYOTO_OPEN_DEMO"] = "1" }
$settings["PAYOTO_STATE_FILE"] = "/home/payoto-state.sqlite"
$settings["SCM_DO_BUILD_DURING_DEPLOYMENT"] = "true"
$settings["PYTHONUNBUFFERED"] = "1"
$settings["WEBSITES_CONTAINER_START_TIME_LIMIT"] = "600"  # the ML libraries (lightgbm, pandas) can make the first start slow
$settings["PAYOTO_PUBLIC_URL"] = "https://$Name.azurewebsites.net"
$settingsFile = "$work\settings.json"
$list = @($settings.Keys | ForEach-Object { [ordered]@{ name = $_; value = [string]$settings[$_]; slotSetting = $false } })
[IO.File]::WriteAllText($settingsFile, (ConvertTo-Json -InputObject $list), (New-Object Text.UTF8Encoding $false))

# 4. Create (idempotent) and deploy. az writes warnings to stderr, so check exit codes instead.
$ErrorActionPreference = "Continue"
function Invoke-Az { & $az @args 2>&1 | Where-Object { $_ -notmatch "^WARNING" } | ForEach-Object { "$_" }; if ($LASTEXITCODE -ne 0) { throw "az $($args[0..2] -join ' ') failed" } }
function Test-Exists { & $az @args -o none 2>&1 | Out-Null; return $LASTEXITCODE -eq 0 }
try {
  if (-not (Test-Exists group show -n $ResourceGroup)) { Invoke-Az group create -n $ResourceGroup -l $Location -o none }
  $plan = "$Name-plan"
  if (-not (Test-Exists appservice plan show -g $ResourceGroup -n $plan)) {
    Invoke-Az appservice plan create -g $ResourceGroup -n $plan --is-linux --sku $Sku -l $Location -o none
  }
  if (-not (Test-Exists webapp show -g $ResourceGroup -n $Name)) {
    Invoke-Az webapp create -g $ResourceGroup -p $plan -n $Name --runtime "PYTHON:3.12" -o none
  }
  Invoke-Az webapp config set -g $ResourceGroup -n $Name --always-on true --http20-enabled true --min-tls-version 1.2 `
    --startup-file "cd backend && python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'" -o none
  Invoke-Az webapp update -g $ResourceGroup -n $Name --https-only true -o none
  Invoke-Az webapp config appsettings set -g $ResourceGroup -n $Name --settings "@$settingsFile" -o none
} finally { Remove-Item $settingsFile -Force -ErrorAction SilentlyContinue }
# The synchronous deploy can hang on its status poll, so start it async and poll the deployment log.
$startedAt = (Get-Date).ToUniversalTime()
Invoke-Az webapp deploy -g $ResourceGroup -n $Name --src-path $zip --type zip --async true -o none
for ($i = 0; $i -lt 90; $i++) {
  Start-Sleep 10
  $last = & $az webapp log deployment list -g $ResourceGroup -n $Name --query "[0]" -o json 2>$null | ConvertFrom-Json
  if ($last -and $last.complete -and ([datetime]$last.end_time).ToUniversalTime() -gt $startedAt) {
    if ($last.status -ne 4) { throw "Deployment failed (status $($last.status)). See: az webapp log deployment show -g $ResourceGroup -n $Name" }
    break
  }
}

$url = "https://$Name.azurewebsites.net"
Write-Host ""
Write-Host "Deployed: $url/ui/" -ForegroundColor Green
Write-Host "Health:   $url/health"
Write-Host "Demo login link (stores the access key on the device, then hides it):"
Write-Host "          $url/ui/#unlock=$($saved['PAYOTO_DEMO_ACCESS_KEY'])"
