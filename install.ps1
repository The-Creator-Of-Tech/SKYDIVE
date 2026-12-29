param([switch]$Voice, [switch]$LiveVoice)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$hasPython = $false
if (Get-Command python -ErrorAction SilentlyContinue) {
    & python -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3,12) else 1)'
    $hasPython = $LASTEXITCODE -eq 0
}
if ($hasPython) {
    python -m venv .venv
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    py -3.12 -m venv .venv
} else {
    throw 'Install official Python 3.12 for Windows first.'
}
if ($LASTEXITCODE -ne 0) { throw 'Python environment creation failed.' }
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
& $python -m pip install --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Core dependency installation failed.' }
if ($Voice) {
    & $python -m pip install --disable-pip-version-check -r requirements-voice.txt
    if ($LASTEXITCODE -ne 0) { throw 'Optional local speech installation failed.' }
}
if ($LiveVoice) {
    & $python -m pip install --disable-pip-version-check -r requirements-live.txt
    if ($LASTEXITCODE -ne 0) { throw 'Optional Live voice installation failed.' }
}
& $python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw 'Tests failed. Do not assume installation passed.' }
Write-Output 'Aero Workbench installed in this folder. Start with .\start.ps1.'
