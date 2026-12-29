$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run .\install.ps1 first.' }
& $python -m skydive_assist
if ($LASTEXITCODE -ne 0) { throw 'Aero Workbench stopped with an error.' }
