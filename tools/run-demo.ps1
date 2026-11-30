# Start the PAYOTO backend on this machine for a demo.
#   .\tools\run-demo.ps1            live: BoC + Jinius sandboxes (keys from the repo-root .env)
#   .\tools\run-demo.ps1 -Mock      no outside calls, same story with made-up references
# Settings are changed only while the server runs and put back afterwards, so a -Mock run never
# leaks into a later live run. Mock and live keep separate saved state.
param([switch]$Mock, [int]$Port = 8000)
$ErrorActionPreference = "Stop"
$names = "BOC_MODE", "JINIUS_MODE", "PAYOTO_STATE_FILE", "PAYOTO_SECRET_KEY", "PAYOTO_DEMO_ACCESS_KEY"
$before = @{}
foreach ($n in $names) { $before[$n] = [Environment]::GetEnvironmentVariable($n, "Process") }
Push-Location (Join-Path $PSScriptRoot "..\backend")
try {
  if ($Mock) {
    $env:BOC_MODE = "mock"; $env:JINIUS_MODE = "mock"
    if (-not $before["PAYOTO_STATE_FILE"]) { $env:PAYOTO_STATE_FILE = "payoto-state-mock.sqlite" }
    Write-Host "MOCK mode: no BoC or Jinius calls" -ForegroundColor Yellow
  } else {
    # Let .env decide the modes, not something left over in this window.
    Remove-Item Env:BOC_MODE, Env:JINIUS_MODE -ErrorAction SilentlyContinue
    if (-not $before["PAYOTO_STATE_FILE"]) { $env:PAYOTO_STATE_FILE = "payoto-state.sqlite" }
    Write-Host "LIVE mode: BoC + Jinius sandboxes from .env" -ForegroundColor Green
  }
  # Live mode signs logins with PAYOTO_SECRET_KEY; a phone (for the NFC tap) logs in with
  # PAYOTO_DEMO_ACCESS_KEY, shown to it as a QR code under "Connect a phone". Both must stay the
  # same across restarts or the phone is disconnected. Taken from, in order: this window, the
  # repo-root .env, then backend\payoto-demo-keys.local (git-ignored, next to the state file).
  # If none has one, it is made once and saved to that file. Never printed.
  function Read-KeyValues([string]$path) {
    $out = @{}
    if (-not (Test-Path $path)) { return $out }
    foreach ($line in Get-Content $path) {
      $t = $line.Trim()
      if (-not $t -or $t.StartsWith("#") -or -not $t.Contains("=")) { continue }
      $i = $t.IndexOf("=")
      $out[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Split("#")[0].Trim()  # same rule as app/shared/env.py
    }
    return $out
  }
  function New-Key([int]$size) {
    $bytes = New-Object byte[] $size
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return [Convert]::ToBase64String($bytes).Replace("+", "-").Replace("/", "_")
  }
  $dotEnv = Read-KeyValues (Join-Path $PSScriptRoot "..\.env")
  $keysFile = "payoto-demo-keys.local"
  $saved = Read-KeyValues $keysFile
  $sizes = @{ "PAYOTO_SECRET_KEY" = 32; "PAYOTO_DEMO_ACCESS_KEY" = 18 }
  $made = $false
  foreach ($k in $sizes.Keys) {
    if ([Environment]::GetEnvironmentVariable($k, "Process")) { continue }
    $v = $dotEnv[$k]
    if (-not $v) { $v = $saved[$k] }
    if (-not $v) { $v = New-Key $sizes[$k]; $saved[$k] = $v; $made = $true }
    [Environment]::SetEnvironmentVariable($k, $v, "Process")
  }
  if ($made) {
    $lines = foreach ($k in $saved.Keys) { "$k=$($saved[$k])" }
    Set-Content -Path $keysFile -Value $lines -Encoding ascii
    Write-Host "Saved new demo keys to backend\$keysFile (git-ignored)" -ForegroundColor Yellow
  }
  $py = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
  Start-Job { Start-Sleep 4; Start-Process "http://localhost:$using:Port/ui/" } | Out-Null
  & $py -m uvicorn app.main:app --host 0.0.0.0 --port $Port
} finally {
  foreach ($n in $names) { [Environment]::SetEnvironmentVariable($n, $before[$n], "Process") }
  Pop-Location
}
