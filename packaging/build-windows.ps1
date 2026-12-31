param(
    [Parameter(Mandatory=$true)][string]$Compiler,
    [string]$OutputDirectory
)
$ErrorActionPreference='Stop'
$repo=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).ProviderPath
Set-Location $repo
& python -c 'import struct,sys; sys.exit(0 if sys.platform=="win32" and sys.version_info[:2]==(3,12) and struct.calcsize("P")==8 else 1)'
if ($LASTEXITCODE -ne 0) { throw 'Build requires Windows x64 Python 3.12.' }
$compilerPath=(Resolve-Path -LiteralPath $Compiler).ProviderPath
if ([IO.Path]::GetFileName($compilerPath) -ne 'ISCC.exe') { throw 'Select the installed Inno Setup compiler ISCC.exe.' }
if (-not $OutputDirectory) { $OutputDirectory=Join-Path $repo 'dist\installer' }
$out=[IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Path $out -Force | Out-Null
$root=Join-Path $repo ('build\windows-package-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $root -Force | Out-Null
$venv=Join-Path $root 'venv'
& python -m venv $venv
if ($LASTEXITCODE -ne 0) { throw 'Build environment creation failed.' }
$py=Join-Path $venv 'Scripts\python.exe'
& $py -m pip install --disable-pip-version-check -r requirements-package.txt
if ($LASTEXITCODE -ne 0) { throw 'Build dependencies failed.' }
& $py -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Build dependencies inconsistent.' }
& $py -c "from comtypes.client import GetModule; GetModule('UIAutomationCore.dll')"
if ($LASTEXITCODE -ne 0) { throw 'UI Automation interop generation failed.' }
$spec=Join-Path $root 'spec'
New-Item -ItemType Directory -Path $spec | Out-Null
$mainDist=Join-Path $root 'main-dist'
$mainArgs=@('--noconfirm','--clean','--onedir','--windowed','--name','AeroWorkbench',
    '--paths',$repo,'--distpath',$mainDist,'--workpath',(Join-Path $root 'main-work'),'--specpath',$spec,
    '--collect-all','vosk','--collect-all','_sounddevice_data','--hidden-import','_cffi_backend',
    '--hidden-import','sounddevice','--collect-submodules','websockets',
    '--collect-all','comtypes','--hidden-import','comtypes.gen.UIAutomationClient','packaging/workbench_entry.py')
& $py -m PyInstaller @mainArgs
if ($LASTEXITCODE -ne 0) { throw 'GUI executable packaging failed.' }
$appDir=Join-Path $mainDist 'AeroWorkbench'
if (-not (Test-Path -LiteralPath (Join-Path $appDir 'AeroWorkbench.exe') -PathType Leaf)) {
    throw 'Expected desktop GUI executable missing.'
}
# Optional offline hands-free model, bundled as installer-owned static data.
# No runtime download, no microphone consent or provider configuration here.
$wakeArchive=Join-Path $root 'vosk-model-small-en-us-0.15.zip'
Invoke-WebRequest -Uri 'https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip' -OutFile $wakeArchive -TimeoutSec 120
if ((Get-FileHash -LiteralPath $wakeArchive -Algorithm SHA256).Hash.ToLowerInvariant() -ne '30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498') {
    throw 'Pinned official offline wake model checksum mismatch.'
}
& $py packaging/bundle_wake_model.py $wakeArchive $appDir
if ($LASTEXITCODE -ne 0) { throw 'Official offline wake model extraction failed.' }
# No practice workspace executable is bundled in this real desktop candidate.
$docs=Join-Path $appDir 'docs'
New-Item -ItemType Directory -Path $docs | Out-Null
Copy-Item -LiteralPath (Join-Path $repo 'README.md') -Destination (Join-Path $docs 'README.md')
Get-ChildItem -LiteralPath (Join-Path $repo 'docs') -File -Filter '*.md' | Copy-Item -Destination $docs
& $py packaging/collect_notices.py (Join-Path $docs 'third-party-notices')
if ($LASTEXITCODE -ne 0) { throw 'Dependency notice collection failed.' }
# MIT source adaptation notice and unchanged pinned upstream license are
# distributed with the frozen application, not just in the source checkout.
$upstreamNotice=Join-Path $repo 'third_party\freefall\LICENSE'
if ((Get-FileHash -LiteralPath $upstreamNotice -Algorithm SHA256).Hash.ToLowerInvariant() -ne '88609e5af51d7179633b2f967375596b4d99dc9f3c58d713d3be57b23ba9d9ad') {
    throw 'Pinned Freefall MIT license bytes do not match reviewed upstream.'
}
Copy-Item -LiteralPath (Join-Path $repo 'THIRD_PARTY_NOTICES.md') -Destination (Join-Path $docs 'THIRD_PARTY_NOTICES.md')
$sourceNotice=Join-Path $docs 'third-party-notices\freefall-source'
New-Item -ItemType Directory -Path $sourceNotice | Out-Null
Copy-Item -LiteralPath $upstreamNotice -Destination (Join-Path $sourceNotice 'LICENSE')
# Independently sourced ISO language label data; preserve code/data source
# and complete upstream license/attribution in the installed product.
$languageNotice=Join-Path $docs 'third-party-notices\iso-codes-language-labels'
New-Item -ItemType Directory -Path $languageNotice | Out-Null
Copy-Item -LiteralPath (Join-Path $repo 'third_party\iso-codes\LGPL-2.1.txt') -Destination (Join-Path $languageNotice 'LGPL-2.1.txt')
Copy-Item -LiteralPath (Join-Path $repo 'third_party\iso-codes\COPYRIGHT') -Destination (Join-Path $languageNotice 'COPYRIGHT')
Copy-Item -LiteralPath (Join-Path $repo 'skydive_assist\language_labels.py') -Destination (Join-Path $languageNotice 'language_labels.py')
$wakeNotice=Join-Path $docs 'third-party-notices\vosk-offline-model'
New-Item -ItemType Directory -Path $wakeNotice | Out-Null
# Include a full Apache-2.0 license text independently of whether the upstream
# ZIP includes its own LICENSE/NOTICE. Original archive files remain intact.
& $py -c "from pathlib import Path; import hashlib; assert hashlib.sha256(Path('third_party/VOSK-MODEL-LICENSE.txt').read_bytes().replace(b'\r\n',b'\n')).hexdigest()=='cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30'"
if ($LASTEXITCODE -ne 0) { throw 'Reviewed full Apache-2.0 license text mismatch.' }
Copy-Item -LiteralPath (Join-Path $repo 'third_party\VOSK-MODEL-LICENSE.txt') -Destination (Join-Path $wakeNotice 'LICENSE.txt')

& $py -m pip freeze | Set-Content -LiteralPath (Join-Path $docs 'build-dependencies.txt') -Encoding UTF8
$installer=Join-Path $out 'Aero-Workbench-Windows-Setup.exe'
if (Test-Path -LiteralPath $installer) { throw 'Refusing to overwrite an existing installer output; choose a new output directory.' }
& $compilerPath "/DSourceDir=$appDir" "/DOutputDir=$out" (Join-Path $PSScriptRoot 'AeroWorkbench.iss')
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compilation failed.' }
if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) { throw 'No installer executable was produced.' }
$hash=(Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  Aero-Workbench-Windows-Setup.exe" | Set-Content -LiteralPath (Join-Path $out 'SHA256SUMS.txt') -Encoding ASCII
Write-Output "Built unsigned installer: $installer, SHA256 $hash"
