param(
    [Parameter(Mandatory=$true)][string]$Installer,
    [Parameter(Mandatory=$true)][string]$EvidenceDirectory
)
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:AERO_DISPOSABLE_INSTALL_TEST -ne '1') {
    throw 'This destructive synthetic install/uninstall test runs only on an explicitly disposable GitHub-hosted runner.'
}
$knownApp=Join-Path $env:LOCALAPPDATA 'Programs\AeroWorkbench'
$knownShortcut=Join-Path ([Environment]::GetFolderPath('Programs')) 'Aero Workbench'
$knownDesktop=Join-Path ([Environment]::GetFolderPath('Desktop')) 'Aero Workbench.lnk'
$registered=@(Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*','HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*','HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue | Where-Object {$_.DisplayName -eq 'Aero Workbench' -or $_.PSChildName -like '*AB6D0832-FD6A-4E26-9064-5C2D7705D12C*'})
if ($registered.Count -or (Test-Path -LiteralPath $knownApp) -or (Test-Path -LiteralPath $knownShortcut) -or (Test-Path -LiteralPath $knownDesktop)) {
    throw 'Existing Aero Workbench product registration, directory or shortcut detected. Refusing test installation.'
}
$installer=(Resolve-Path -LiteralPath $Installer).ProviderPath
$evidence=[IO.Path]::GetFullPath($EvidenceDirectory)
New-Item -ItemType Directory -Path $evidence -Force | Out-Null
$testRoot=Join-Path ([IO.Path]::GetTempPath()) ('AeroWorkbench-install-test-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testRoot | Out-Null
$installRoot=Join-Path $testRoot 'installation'
$selftest=Join-Path $testRoot ('AeroWorkbench-selftest-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $selftest | Out-Null
$userPath=[Environment]::GetEnvironmentVariable('Path','User')
$machinePath=[Environment]::GetEnvironmentVariable('Path','Machine')
$shortcut=Join-Path ([Environment]::GetFolderPath('Programs')) 'Aero Workbench\Aero Workbench.lnk'
$controlsShortcut=Join-Path ([Environment]::GetFolderPath('Programs')) 'Aero Workbench\Aero Workbench Controls.lnk'
$uninstaller=$null
$checks=[System.Collections.Generic.List[string]]::new()
function Assert-True([bool]$condition,[string]$message) {
    if (-not $condition) { throw $message }
}
function Wait-OwnProcess($process,[int]$Milliseconds,[string]$label) {
    if (-not $process.WaitForExit($Milliseconds)) {
        # Hosted CI owns this exact test process, never an enumerated external app.
        $process.Kill()
        $process.WaitForExit()
        throw "$label timed out."
    }
    if ($process.ExitCode -ne 0) { throw "$label exited with $($process.ExitCode)." }
}
try {
    $args=@('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/SP-',
            ('/DIR="{0}"' -f $installRoot),('/LOG="{0}"' -f (Join-Path $evidence 'install.log')))
    $setup=Start-Process -FilePath $installer -ArgumentList $args -WindowStyle Hidden -PassThru
    Wait-OwnProcess $setup 120000 'Actual installer'
    $app=Join-Path $installRoot 'AeroWorkbench.exe'
    $child=Join-Path $installRoot 'workspace\AeroWorkspace.exe'
    Assert-True (Test-Path -LiteralPath $app -PathType Leaf) 'Installed GUI missing.'
    $installedAppSha=(Get-FileHash -LiteralPath $app -Algorithm SHA256).Hash.ToLowerInvariant()
    Write-Output "Exact installed AeroWorkbench.exe SHA256: $installedAppSha"
    Assert-True (-not (Test-Path -LiteralPath $child)) 'Unexpected retired practice workspace binary.'
    $uninstallers=@(Get-ChildItem -LiteralPath $installRoot -Filter 'unins*.exe' -File)
    Assert-True ($uninstallers.Count -eq 1) 'Expected exactly one actual uninstaller.'
    $uninstaller=$uninstallers[0].FullName
    $checks.Add('fresh actual installer completed')
    $sourceLicense=Join-Path $installRoot 'docs\third-party-notices\freefall-source\LICENSE'
    $sourceNotices=Join-Path $installRoot 'docs\THIRD_PARTY_NOTICES.md'
    Assert-True (Test-Path -LiteralPath $sourceLicense -PathType Leaf) 'Installed Freefall MIT source license missing.'
    Assert-True ((Get-FileHash -LiteralPath $sourceLicense -Algorithm SHA256).Hash.ToLowerInvariant() -eq '88609e5af51d7179633b2f967375596b4d99dc9f3c58d713d3be57b23ba9d9ad') 'Installed Freefall MIT source license hash mismatch.'
    Assert-True (Test-Path -LiteralPath $sourceNotices -PathType Leaf) 'Installed third-party source attribution missing.'
    Assert-True ((Get-Content -LiteralPath $sourceNotices -Raw).Contains('548a00995765f6f5c8c3d8b6a3b9ddf98026ba88')) 'Installed third-party source attribution missing exact pin.'
    $checks.Add('actual installed Freefall pinned MIT license and source attribution verified')
    $languageNotice=Join-Path $installRoot 'docs\third-party-notices\iso-codes-language-labels'
    Assert-True (Test-Path -LiteralPath (Join-Path $languageNotice 'LGPL-2.1.txt') -PathType Leaf) 'Installed ISO language data license missing.'
    Assert-True (Test-Path -LiteralPath (Join-Path $languageNotice 'COPYRIGHT') -PathType Leaf) 'Installed ISO language data attribution missing.'
    Assert-True (Test-Path -LiteralPath (Join-Path $languageNotice 'language_labels.py') -PathType Leaf) 'Installed ISO language label source missing.'
    Assert-True ((Get-FileHash -LiteralPath (Join-Path $languageNotice 'LGPL-2.1.txt') -Algorithm SHA256).Hash.ToLowerInvariant() -eq '20e50fe7aae3e56378ebf0417d9de904f55a0e61e4df315333e632a4d3555d95') 'Installed ISO data license hash mismatch.'
    Assert-True ((Get-FileHash -LiteralPath (Join-Path $languageNotice 'COPYRIGHT') -Algorithm SHA256).Hash.ToLowerInvariant() -eq 'b4a6e2b2bc6da873681c10864549cf99dab65269181de2bd59779fa622b72652') 'Installed ISO data attribution hash mismatch.'
    Assert-True ((Get-FileHash -LiteralPath (Join-Path $languageNotice 'language_labels.py') -Algorithm SHA256).Hash.ToLowerInvariant() -eq 'c0fe9a9a25f0cfc662270383123b4086af61a2ea3d9c5a543a06344167049c8e') 'Installed ISO language label source hash mismatch.'
    $checks.Add('actual installed ISO language data source and license notice verified')


    Assert-True (Test-Path -LiteralPath $shortcut -PathType Leaf) 'Per-user Start menu shortcut missing.'
    $wsh=New-Object -ComObject WScript.Shell
    $link=$wsh.CreateShortcut($shortcut)
    Assert-True ([IO.Path]::GetFullPath($link.TargetPath) -ieq [IO.Path]::GetFullPath($app)) 'Shortcut target mismatch.'
    $checks.Add('actual shortcut targets installed GUI')
    Assert-True (Test-Path -LiteralPath $controlsShortcut -PathType Leaf) 'Accessible Controls shortcut missing.'
    $controlLink=$wsh.CreateShortcut($controlsShortcut)
    Assert-True (([IO.Path]::GetFullPath($controlLink.TargetPath) -ieq [IO.Path]::GetFullPath($app)) -and ($controlLink.Arguments -eq '--controls')) 'Controls shortcut target or arguments mismatch.'
    $checks.Add('actual accessible Controls shortcut targets installed GUI with --controls')
    # Run the installed GUI entrypoint, not a source virtual environment.
    $verified=Start-Process -FilePath $app -ArgumentList @('--self-test',('"{0}"' -f $selftest)) -WorkingDirectory $testRoot -PassThru
    try {
        Wait-OwnProcess $verified 90000 'Installed GUI self-test'
    } finally {
        # Preserve exact diagnostics even if the real installed test fails.
        foreach ($name in @('report.json','floating-evidence.png','floating-live-diagnostic.png','workspace-output-evidence.png')) {
            $available=Join-Path $selftest $name
            if (Test-Path -LiteralPath $available -PathType Leaf) {
                Copy-Item -LiteralPath $available -Destination (Join-Path $evidence $name)
            }
        }
    }
    $reportPath=Join-Path $selftest 'report.json'
    Assert-True (Test-Path -LiteralPath $reportPath) 'Installed app self-test omitted report.'
    $report=Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
    Assert-True ($report.result -eq 'passed' -and $report.frozen -eq $true) 'Packaged GUI self-test did not pass as frozen executable.'
    Assert-True ($report.mode -eq 'real desktop controller installed lifecycle') 'Wrong packaged entrypoint.'
    $checks.Add('actual installed frozen floating desktop controller started and exited')
    $checks.Add('global emergency shortcut registration and release verified')
    $checks.Add('no-target task refusal and local provider setup verified')
    if ($report.floating_image_sha256) {
        $image=Join-Path $selftest 'floating-evidence.png'
        Assert-True ((Get-FileHash -LiteralPath $image -Algorithm SHA256).Hash.ToLowerInvariant() -eq $report.floating_image_sha256) 'Floating evidence hash mismatch.'
        $checks.Add('actual app-only floating controller screenshot hash verified')
    }
    if ($report.live_missing_key_image_sha256) {
        $liveImage=Join-Path $selftest 'floating-live-diagnostic.png'
        Assert-True ((Get-FileHash -LiteralPath $liveImage -Algorithm SHA256).Hash.ToLowerInvariant() -eq $report.live_missing_key_image_sha256) 'Live diagnostic evidence hash mismatch.'
        $checks.Add('actual standalone Live missing-key diagnostic screenshot hash verified')
    }
    if ($report.workspace_output_image_sha256) {
        $workspaceImage=Join-Path $selftest 'workspace-output-evidence.png'
        Assert-True ((Get-FileHash -LiteralPath $workspaceImage -Algorithm SHA256).Hash.ToLowerInvariant() -eq $report.workspace_output_image_sha256) 'Workspace output evidence hash mismatch.'
        $checks.Add('actual app-only reviewed local workspace output screenshot hash verified')
    }
    # Run a separate installed frozen acoustic wake verification. The fixed
    # model is resolved from this actual package; no source/env model path.
    $installedWakeModel=Join-Path $installRoot 'models\vosk-model-small-en-us-0.15'
    $installedWakeManifest=Join-Path $installRoot 'models\vosk-model-small-en-us-0.15.sha256.json'
    Assert-True (Test-Path -LiteralPath $installedWakeModel -PathType Container) 'Expected exact installed offline wake model directory missing.'
    Assert-True (Test-Path -LiteralPath $installedWakeManifest -PathType Leaf) 'Expected exact installed offline wake model manifest missing.'
    $wakeSelftest=Join-Path $testRoot ('AeroWorkbench-selftest-'+[guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $wakeSelftest | Out-Null
    $wakeProcess=Start-Process -FilePath $app -ArgumentList @('--self-test-wake',('"{0}"' -f $wakeSelftest)) -WorkingDirectory $testRoot -PassThru
    try {
        Wait-OwnProcess $wakeProcess 90000 'Installed offline wake acoustic self-test'
    } finally {
        $wakeReportPath=Join-Path $wakeSelftest 'report.json'
        if (Test-Path -LiteralPath $wakeReportPath -PathType Leaf) {
            Copy-Item -LiteralPath $wakeReportPath -Destination (Join-Path $evidence 'wake-acoustic-report.json')
        }
    }
    Assert-True (Test-Path -LiteralPath $wakeReportPath -PathType Leaf) 'Installed wake acoustic self-test omitted report.'
    $wakeReport=Get-Content -LiteralPath $wakeReportPath -Raw | ConvertFrom-Json
    Assert-True ($wakeReport.result -eq 'passed' -and $wakeReport.frozen -eq $true -and $wakeReport.mode -eq 'installed offline wake acoustic acceptance') 'Installed exact bundled Vosk acoustic self-test failed.'
    Assert-True ($wakeReport.model -eq 'vosk-model-small-en-us-0.15' -and $wakeReport.installed_manifest_verified -eq $true -and $wakeReport.expected_build_archive_sha256 -eq '30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498') 'Installed model identity or file integrity did not verify.'
    Assert-True ($wakeReport.checks.Count -eq 4 -and $wakeReport.microphone_recording_tested -eq $false -and $wakeReport.real_provider_tested -eq $false -and $wakeReport.speaker_playback_tested -eq $false -and $wakeReport.actual_native_external_apps_tested -eq $false) 'Unexpected installed acoustic self-test evidence scope.'
    $checks.Add('installed exact model manifest and actual SAPI generated memory to native Vosk addressed/unaddressed and read-only reply positive/negative checks verified; not microphone/provider playback')
    $doc=Join-Path $testRoot 'unrelated-outside-file.txt'
    [IO.File]::WriteAllText($doc,'preserve outside user file')
    $docHash=(Get-FileHash -LiteralPath $doc -Algorithm SHA256).Hash.ToLowerInvariant()
    # User-owned/unrelated data deliberately left inside and outside install
    # root must not be erased by uninstallation.
    $keep=Join-Path $installRoot 'unrelated-user-note.txt'
    [IO.File]::WriteAllText($keep,'preserve unrelated user file')
    $u=Start-Process -FilePath $uninstaller -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/LOG="{0}"' -f (Join-Path $evidence 'uninstall.log'))) -WindowStyle Hidden -PassThru
    Wait-OwnProcess $u 120000 'Actual uninstaller'
    $uninstaller=$null
    Start-Sleep -Seconds 2
    Assert-True (-not (Test-Path -LiteralPath $app)) 'GUI executable remains after uninstall.'
    Assert-True (-not (Test-Path -LiteralPath $installedWakeModel)) 'Exact bundled offline wake model remains after uninstall.'
    Assert-True (-not (Test-Path -LiteralPath $installedWakeManifest)) 'Exact bundled offline wake model manifest remains after uninstall.'
    $checks.Add('actual uninstall removed exact bundled wake model and manifest')
    Assert-True (-not (Test-Path -LiteralPath $child)) 'Native child remains after uninstall.'
    Assert-True (-not (Test-Path -LiteralPath $shortcut)) 'Start menu shortcut remains after uninstall.'
    Assert-True (-not (Test-Path -LiteralPath $controlsShortcut)) 'Controls shortcut remains after uninstall.'
    Assert-True ((Get-Content -LiteralPath $keep -Raw) -eq 'preserve unrelated user file') 'Unrelated in-folder file was deleted/changed.'
    Assert-True ((Get-FileHash -LiteralPath $doc -Algorithm SHA256).Hash.ToLowerInvariant() -eq $docHash) 'Unrelated outside file was changed.'
    Assert-True ([Environment]::GetEnvironmentVariable('Path','User') -eq $userPath) 'User PATH changed.'
    Assert-True ([Environment]::GetEnvironmentVariable('Path','Machine') -eq $machinePath) 'Machine PATH changed.'
    $uninstallEntries=@(Get-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue | Where-Object {$_.DisplayName -eq 'Aero Workbench'})
    Assert-True ($uninstallEntries.Count -eq 0) 'Product uninstall registry entry remains.'
    $checks.Add('actual scoped uninstall removed binaries, shortcut and registration')
    $checks.Add('unrelated in-folder and outside files preserved')
    $checks.Add('user and machine PATH unchanged')
    @{result='passed'; installed_executable_sha256=$installedAppSha; installer_sha256=(Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant();checks=$checks; selftest=$report; wake_acoustic_selftest=$wakeReport} |
        ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $evidence 'installer-validation.json') -Encoding UTF8
    Write-Output 'ACTUAL INSTALL / REAL FLOATING CONTROLLER / HOTKEY / EXIT / UNINSTALL PASS'
} finally {
    if ($uninstaller -and (Test-Path -LiteralPath $uninstaller -PathType Leaf)) {
        # Clean only the exact already-created test installation if a check fails.
        $cleanup=Start-Process -FilePath $uninstaller -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART') -WindowStyle Hidden -PassThru
        if (-not $cleanup.WaitForExit(120000)) { $cleanup.Kill() }
    }
}
