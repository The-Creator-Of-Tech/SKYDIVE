param([switch]$Voice)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    throw 'Install official Python 3.12 for Windows with the Python launcher first.'
}
py -3.12 -m venv .venv
if ($LASTEXITCODE -ne 0) { throw 'Python environment creation failed.' }
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $python -m pip install --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Core dependency installation failed.' }
if ($Voice) {
    & $python -m pip install --disable-pip-version-check -r requirements-voice.txt
    if ($LASTEXITCODE -ne 0) { throw 'Optional voice installation failed.' }
}
& $python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw 'Tests failed. Do not assume installation passed.' }
Write-Output 'Aero Workbench installed in this folder. Start with .\start.ps1.'
