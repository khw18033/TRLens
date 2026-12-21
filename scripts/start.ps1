# TRLens: start (Windows PowerShell). Serves the screen on http://127.0.0.1:<port>/ (loopback only).
#   powershell -ExecutionPolicy Bypass -File scripts\start.ps1 [-Port 8090] [-FakeGateway] [-Sample]
# -FakeGateway: development without a real gateway. Starts web\tests\fake_gateway.py on
# http://127.0.0.1:18080 (no sign-in, answers from the sample jobs) and points
# TRLens at it.
# -Sample: sample mode (same as scripts\start_sample.ps1): sample jobs labelled Sample data, nothing
# is sent to the gateway. No gateway or model is needed.
param([int]$Port = 0, [switch]$FakeGateway, [switch]$Sample)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$web = Join-Path $root "web"
$vpy = Join-Path $web ".venv\Scripts\python.exe"
if (-not (Test-Path $vpy)) { throw "Run scripts\install.ps1 first." }
if ($Port -eq 0) {
  $cfgFile = Join-Path $web "config.json"
  $Port = 8090
  if (Test-Path $cfgFile) { $c = Get-Content $cfgFile -Raw -Encoding UTF8 | ConvertFrom-Json; if ($c.port) { $Port = [int]$c.port } }
}
if ($Sample) { $env:TRLENS_SAMPLES = "1"; Write-Host "SAMPLE MODE: sample jobs, labelled Sample data; nothing is sent to the gateway." }
else { $env:TRLENS_SAMPLES = "0" }
if ($FakeGateway) {
  $fg = Start-Process -FilePath $vpy -ArgumentList @((Join-Path $web "tests\fake_gateway.py"), "--port", "18080", "--open") -PassThru -NoNewWindow
  $env:TRLENS_GATEWAY_URL = "http://127.0.0.1:18080"
  Write-Host "Fake gateway (development only): http://127.0.0.1:18080"
}
Write-Host "TRLens: http://127.0.0.1:$Port/   (Ctrl+C to stop)"
try {
  Push-Location $web
  & $vpy -m uvicorn app.main:app --host 127.0.0.1 --port $Port
} finally {
  Pop-Location
  if ($fg) { Stop-Process -Id $fg.Id -ErrorAction SilentlyContinue }
}
