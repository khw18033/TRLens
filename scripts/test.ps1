# TRLens: all automatic tests (Windows PowerShell). Needs scripts\install.ps1 -Dev, Node 22+ and Chrome or Edge.
# Runs every step even when one fails, and saves the output of each step and a summary in
# test-results\<date-time>_auto\ (ignored by Git), for review later.
$root = Split-Path -Parent $PSScriptRoot
$vpy = Join-Path $root "web\.venv\Scripts\python.exe"
$out = Join-Path $root ("test-results\" + (Get-Date -Format "yyyyMMdd-HHmmss") + "_auto")
New-Item -ItemType Directory -Force $out | Out-Null
$sum = Join-Path $out "summary.txt"
$commit = (git -C $root rev-parse --short HEAD 2>$null)
@("TRLens automatic tests", "date:   $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')", "commit: $commit", "") | Set-Content -Encoding utf8 $sum
$env:PYTHONDONTWRITEBYTECODE = "1"
$failed = 0
function Invoke-Step([string]$name, [string]$exe, [string[]]$stepArgs) {
  Write-Host "== $name"
  $log = Join-Path $out "$name.log"
  $t0 = Get-Date
  & $exe @stepArgs *> $log
  $code = $LASTEXITCODE
  $secs = [int]((Get-Date) - $t0).TotalSeconds
  Get-Content $log -Tail 3
  $last = (Select-String -Path $log -Pattern 'passed|failed|ok$|problems' | Select-Object -Last 1).Line
  $r = if ($code -eq 0) { "PASS" } else { "FAIL (exit $code)"; $script:failed++ }
  ("{0,-12} {1,-16} {2,4}s  {3}" -f $name, $r, $secs, $last) | Add-Content -Encoding utf8 $sum
}
Push-Location (Join-Path $root "web")
try {
  Invoke-Step "pytest" $vpy @("-m", "pytest", "tests", "-q", "-p", "no:cacheprovider")
  Invoke-Step "publicjob" "node" @("tests\test_publicjob.mjs")
  Invoke-Step "i18n" "node" @("tests\test_i18n.mjs")
  Invoke-Step "e2e" "node" @("tests\e2e.mjs")
} finally { Pop-Location }
$res = if ($failed -eq 0) { "RESULT: all steps passed" } else { "RESULT: $failed step(s) failed" }
@("", $res) | Add-Content -Encoding utf8 $sum
Get-Content $sum
Write-Host "Saved: $out"
if ($failed) { exit 1 }
