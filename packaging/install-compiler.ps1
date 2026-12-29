# CI/bootstrap for the known vendor compiler, not a runtime user dependency.
param([Parameter(Mandatory=$true)][string]$Destination)
$ErrorActionPreference='Stop'
$destination=[IO.Path]::GetFullPath($Destination)
New-Item -ItemType Directory -Path $destination -Force | Out-Null
$download=Join-Path $destination 'innosetup-6.7.4.exe'
$compilerDirectory=Join-Path $destination 'InnoSetup'
$uri='https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe'
Invoke-WebRequest -Uri $uri -OutFile $download
$signature=Get-AuthenticodeSignature -LiteralPath $download
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'CN=Pyrsys B\.V\.') {
    throw 'Vendor compiler signature could not be verified. Refusing to run it.'
}
$arg=@('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/SP-',('/DIR="{0}"' -f $compilerDirectory))
$p=Start-Process -FilePath $download -ArgumentList $arg -WindowStyle Hidden -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "Vendor compiler install failed with exit $($p.ExitCode)." }
$iscc=Join-Path $compilerDirectory 'ISCC.exe'
if (-not (Test-Path -LiteralPath $iscc -PathType Leaf)) { throw 'Expected vendor compiler was not installed.' }
Write-Output $iscc
