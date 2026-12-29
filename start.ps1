param([switch]$Controls)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run .\install.ps1 first.' }
if ($Controls) { & $python -m skydive_assist --controls } else { & $python -m skydive_assist }
if ($LASTEXITCODE -ne 0) { throw 'Aero Workbench stopped with an error.' }
