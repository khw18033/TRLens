# TRLens: start in sample mode (Windows PowerShell). The screen opens the sample jobs, labels
# every result and report "Sample data", and sends nothing to the gateway. No gateway or
# model is needed.
#   powershell -ExecutionPolicy Bypass -File scripts\start_sample.ps1 [-Port 8090]
param([int]$Port = 0)
& (Join-Path $PSScriptRoot "start.ps1") -Port $Port -Sample
