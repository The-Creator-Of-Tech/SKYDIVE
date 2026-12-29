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
$spec=Join-Path $root 'spec'
New-Item -ItemType Directory -Path $spec | Out-Null
$mainDist=Join-Path $root 'main-dist'
$childDist=Join-Path $root 'child-dist'
$mainArgs=@('--noconfirm','--clean','--onedir','--windowed','--name','AeroWorkbench',
    '--paths',$repo,'--distpath',$mainDist,'--workpath',(Join-Path $root 'main-work'),'--specpath',$spec,
    '--collect-all','vosk','--collect-all','_sounddevice_data','--hidden-import','_cffi_backend',
    '--hidden-import','sounddevice','--collect-submodules','websockets','packaging/workbench_entry.py')
& $py -m PyInstaller @mainArgs
if ($LASTEXITCODE -ne 0) { throw 'GUI executable packaging failed.' }
$childArgs=@('--noconfirm','--clean','--onedir','--console','--name','AeroWorkspace',
    '--paths',$repo,'--distpath',$childDist,'--workpath',(Join-Path $root 'child-work'),'--specpath',$spec,
    'packaging/workspace_entry.py')
& $py -m PyInstaller @childArgs
if ($LASTEXITCODE -ne 0) { throw 'Native workspace executable packaging failed.' }
$appDir=Join-Path $mainDist 'AeroWorkbench'
$workspaceSource=Join-Path $childDist 'AeroWorkspace'
$workspaceDest=Join-Path $appDir 'workspace'
if (Test-Path -LiteralPath $workspaceDest) { throw 'Unexpected existing workspace bundle.' }
Copy-Item -LiteralPath $workspaceSource -Destination $workspaceDest -Recurse
foreach ($exe in @((Join-Path $appDir 'AeroWorkbench.exe'),(Join-Path $workspaceDest 'AeroWorkspace.exe'))) {
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw "Missing expected executable: $exe" }
}
$docs=Join-Path $appDir 'docs'
New-Item -ItemType Directory -Path $docs | Out-Null
Copy-Item -LiteralPath (Join-Path $repo 'README.md') -Destination (Join-Path $docs 'README.md')
Get-ChildItem -LiteralPath (Join-Path $repo 'docs') -File -Filter '*.md' | Copy-Item -Destination $docs
& $py packaging/collect_notices.py (Join-Path $docs 'third-party-notices')
if ($LASTEXITCODE -ne 0) { throw 'Dependency notice collection failed.' }
& $py -m pip freeze | Set-Content -LiteralPath (Join-Path $docs 'build-dependencies.txt') -Encoding UTF8
$installer=Join-Path $out 'Aero-Workbench-Windows-Setup.exe'
if (Test-Path -LiteralPath $installer) { throw 'Refusing to overwrite an existing installer output; choose a new output directory.' }
& $compilerPath "/DSourceDir=$appDir" "/DOutputDir=$out" (Join-Path $PSScriptRoot 'AeroWorkbench.iss')
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compilation failed.' }
if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) { throw 'No installer executable was produced.' }
$hash=(Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  Aero-Workbench-Windows-Setup.exe" | Set-Content -LiteralPath (Join-Path $out 'SHA256SUMS.txt') -Encoding ASCII
Write-Output "Built unsigned installer: $installer, SHA256 $hash"
