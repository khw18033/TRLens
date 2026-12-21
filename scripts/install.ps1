# TRLens: install (Windows PowerShell). Creates web\.venv with the pinned dependencies of web\requirements.txt
# and web\config.json from web\config.example.json when it does not exist. Needs Python 3.10 or newer.
#   powershell -ExecutionPolicy Bypass -File scripts\install.ps1 [-Dev]      (-Dev adds the test tools)
param([switch]$Dev)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$web = Join-Path $root "web"
$usePy = [bool](Get-Command py -ErrorAction SilentlyContinue)
function Invoke-BasePython([string[]]$PyArgs) {
  if ($usePy) { & py -3 @PyArgs } else { & python @PyArgs }
  if ($LASTEXITCODE -ne 0) { throw "python $($PyArgs -join ' ') failed" }
}
Invoke-BasePython @("--version")
Invoke-BasePython @("-c", "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)")
$vpy = Join-Path $web ".venv\Scripts\python.exe"
if (-not (Test-Path $vpy)) { Invoke-BasePython @("-m", "venv", (Join-Path $web ".venv")) }
$req = if ($Dev) { "requirements-dev.txt" } else { "requirements.txt" }
& $vpy -m pip install --disable-pip-version-check -q -r (Join-Path $web $req)
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
$cfg = Join-Path $web "config.json"
if (-not (Test-Path $cfg)) { Copy-Item (Join-Path $web "config.example.json") $cfg; Write-Host "Created web\config.json (gateway_url, port)." }
Write-Host "Installed. Start with: powershell -ExecutionPolicy Bypass -File scripts\start.ps1"
