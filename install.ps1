param([switch]$Voice, [switch]$LiveVoice, [switch]$LegacyRegression, [switch]$DependenciesOnly)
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
# Active Live audio is a normal product dependency. -LiveVoice remains
# accepted for compatibility with earlier source installation commands.
& $python -m pip install --disable-pip-version-check -r requirements-live.txt
if ($LASTEXITCODE -ne 0) { throw 'Live voice dependency installation failed.' }
if (-not $DependenciesOnly) {
    & $python -m tests.suite active
    if ($LASTEXITCODE -ne 0) { throw 'Active product tests failed. Do not assume installation passed.' }
    if ($LegacyRegression) {
        & $python -m tests.suite legacy
        if ($LASTEXITCODE -ne 0) { throw 'Historical retired practice tests failed; inspect separate regression evidence.' }
    }
}
Write-Output 'Source dependencies installed. Start the active desktop controller with .\start.ps1 (or -Controls). Native/provider acceptance is separate.'
