# Disposable GitHub-hosted public repository testing only.
# Official supported New-LocalUser and Start-Process -Credential -LoadUserProfile.
# Never change UAC, desktop/windowstation ACLs, user rights or firewalls.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$receipt = Join-Path $PWD 'standard-user-native-evidence.json'
$result = [ordered]@{
    environment = 'BLOCKED: not explicit disposable hosted runner'
    source_commit = '622d421975a18edf791e52979343ecf87df01c0c'
    test_kind = 'native source integration only; not installed GUI or physical PC'
    status = 'NOT_RUN'
    child = $null
    cleanup = 'NOT_NEEDED'
    dependencies = 'NOT_RUN'
}
function Save-Receipt { $result | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $receipt -Encoding utf8 }
# Only fixed categories escape the local pip process; raw output never
# reaches the job log or artifact. Verified versions come from the successful
# actual x64 CI job 162584994896 for this exact public source.
function Install-VerifiedDependencies([string]$python, [string]$destination) {
    $pip = $null
    $raw = $null
    try {
        $info = [System.Diagnostics.ProcessStartInfo]::new()
        $info.FileName = $python
        $info.UseShellExecute = $false
        $info.CreateNoWindow = $true
        $info.RedirectStandardOutput = $true
        $info.RedirectStandardError = $true
        # Use the same runner network/certificate environment as established
        # CI, but never allow another package index or pip config source.
        foreach ($key in @($info.Environment.Keys)) {
            if ($key -like 'PIP_*' -and $key -notin @('PIP_CERT','PIP_PROXY')) {
                $info.Environment.Remove($key) | Out-Null
            }
        }
        $info.Environment['PIP_CONFIG_FILE'] = 'NUL'
        foreach ($arg in @('-m','pip','install','--index-url','https://pypi.org/simple',
                           '--only-binary=:all:','--no-deps','--disable-pip-version-check',
                           '--no-input','--retries','0','--timeout','30','--target',$destination,
                           'Pillow==13.0.0','comtypes==1.5.1','websockets==16.0')) {
            $info.ArgumentList.Add($arg)
        }
        $pip = [System.Diagnostics.Process]::Start($info)
        $stdout = $pip.StandardOutput.ReadToEndAsync()
        $stderr = $pip.StandardError.ReadToEndAsync()
        if (-not $pip.WaitForExit(120000)) {
            $pip.Kill()
            $pip.WaitForExit(5000) | Out-Null
            return 'BLOCKED_TIMEOUT'
        }
        if (-not $stdout.Wait(5000) -or -not $stderr.Wait(5000)) { return 'BLOCKED_TIMEOUT' }
        if ($pip.ExitCode -ne 0) {
            $raw = $stdout.Result + "`n" + $stderr.Result
            if ($raw -match '(?i)CERTIFICATE_VERIFY_FAILED|certificate verify failed|SSLError|TLS handshake') { return 'BLOCKED_TLS' }
            if ($raw -match '(?i)timed? ?out|ReadTimeout|ConnectTimeout') { return 'BLOCKED_TIMEOUT' }
            if ($raw -match '(?i)No matching distribution|Could not find a version|not a supported wheel') { return 'BLOCKED_WHEEL' }
            if ($raw -match '(?i)Connection refused|NameResolutionError|ProxyError|ConnectionError|Temporary failure|Failed to establish|HTTP error (403|407|429)') { return 'BLOCKED_NETWORK_OR_INDEX' }
            if ($raw -match '(?i)PermissionError|Access is denied|WinError 5|No space left|disk full') { return 'BLOCKED_LOCAL_INSTALL' }
            return 'BLOCKED_PIP_REJECTED'
        }
        # Verify only metadata in this dedicated target. No imports, no
        # dependency source code execution for this verification.
        $verify = "import importlib.metadata as m,sys; expected={'pillow':'13.0.0','comtypes':'1.5.1','websockets':'16.0'}; found={d.metadata['Name'].casefold():d.version for d in m.distributions(path=[sys.argv[1]])}; sys.exit(0 if found==expected else 1)"
        & $python -I -B -c $verify $destination *> $null
        if ($LASTEXITCODE -ne 0) { return 'BLOCKED_METADATA_MISMATCH' }
        return 'VERIFIED_EXACT_DEPENDENCIES'
    } catch {
        return 'BLOCKED_LOCAL_INSTALL'
    } finally {
        $raw = $null
        if ($pip) {
            try { if (-not $pip.HasExited) { $pip.Kill() } } catch {}
            $pip.Dispose()
        }
    }
}
Save-Receipt
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:RUNNER_OS -ne 'Windows' -or $env:RUNNER_ARCH -ne 'X64' -or
    $env:GITHUB_REPOSITORY -cne 'The-Creator-Of-Tech/SKYDIVE' -or
    $env:GITHUB_REF -ne 'refs/heads/windows-standard-user-native-preflight-20261229') {
    Write-Host 'BLOCKED: disposable hosted runner guard failed.'
    exit 0
}
$result.environment = 'GitHub-hosted disposable Windows x64'
$result.status = 'BLOCKED: preflight incomplete'
Save-Receipt
$work = $null; $user = $null; $secret = $null; $process = $null; $credential = $null
$stage = 'prepare-work'
try {
    & git diff --quiet 622d421975a18edf791e52979343ecf87df01c0c -- skydive_assist tests requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Source tree differs from exact approved base.' }
    $python = (Get-Command python.exe -CommandType Application).Source
    $work = Join-Path $env:SystemDrive ('AeroStandardCI-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $work | Out-Null
    $result.cleanup = 'PENDING'
    Copy-Item -LiteralPath (Join-Path $PWD 'skydive_assist') -Destination $work -Recurse
    Copy-Item -LiteralPath (Join-Path $PWD 'tests') -Destination $work -Recurse
    Copy-Item -LiteralPath (Join-Path $PWD 'packaging/standard-user-native-child.py') -Destination $work
    $stage = 'dependencies'
    $result.dependencies = Install-VerifiedDependencies $python (Join-Path $work 'deps')
    Save-Receipt
    if ($result.dependencies -ne 'VERIFIED_EXACT_DEPENDENCIES') { throw 'Dependency install or verification failed.' }
    $stage = 'create-ephemeral-standard-user'
    $name = 'AeroCI' + [guid]::NewGuid().ToString('N').Substring(0,12)
    if (Get-LocalUser -Name $name -ErrorAction SilentlyContinue) { throw 'Account name collision.' }
    $secret = [System.Security.SecureString]::new()
    foreach ($ch in 'Aa1!'.ToCharArray()) { $secret.AppendChar($ch) }
    $bytes = [byte[]]::new(32)
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
        $alphabet = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%^&*'
        foreach ($value in $bytes) { $secret.AppendChar($alphabet[$value % $alphabet.Length]) }
    } finally { [Array]::Clear($bytes,0,$bytes.Length); $rng.Dispose() }
    $secret.MakeReadOnly()
    $user = New-LocalUser -Name $name -Password $secret -AccountExpires (Get-Date).AddHours(1) -Description 'Disposable Aero standard-user CI test'
    $usersSid = [System.Security.Principal.SecurityIdentifier]::new('S-1-5-32-545')
    if (-not (Get-LocalGroupMember -SID $usersSid | Where-Object { $_.SID -eq $user.SID })) {
        Add-LocalGroupMember -SID $usersSid -Member $user
    }
    # Explicitly verify direct local group membership is Users only.
    $memberships = @(Get-LocalGroup | ForEach-Object {
        $group = $_
        if (Get-LocalGroupMember -SID $group.SID | Where-Object { $_.SID -eq $user.SID }) { $group.SID.Value }
    })
    if ($memberships.Count -ne 1 -or $memberships[0] -ne 'S-1-5-32-545') { throw 'Unexpected group membership.' }
    $stage = 'grant-disposable-directory-only'
    # Parent-owned manifest and copied code remain read-only to the synthetic
    # user. Only dedicated dependencies/temp/evidence subdirectories may be
    # modified by that user. No ACL outside this newly created folder.
    $manifest = [ordered]@{
        repository = 'The-Creator-Of-Tech/SKYDIVE'
        branch = 'refs/heads/windows-standard-user-native-preflight-20261229'
        source_commit = '622d421975a18edf791e52979343ecf87df01c0c'
        expected_sid = $user.SID.Value
        synthetic_name = $name
    }
    $manifest | ConvertTo-Json -Compress | Set-Content (Join-Path $work 'parent-manifest.json') -Encoding utf8
    New-Item -ItemType Directory -Path (Join-Path $work 'temp') | Out-Null
    New-Item -ItemType Directory -Path (Join-Path $work 'evidence') | Out-Null
    $acl = Get-Acl -LiteralPath $work
    $acl.SetAccessRuleProtection($true, $false)
    $parentSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    $systemSid = [System.Security.Principal.SecurityIdentifier]::new('S-1-5-18')
    foreach ($trustedSid in @($parentSid, $systemSid)) {
        $acl.AddAccessRule([System.Security.AccessControl.FileSystemAccessRule]::new(
            $trustedSid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow'))
    }
    $acl.AddAccessRule([System.Security.AccessControl.FileSystemAccessRule]::new(
        $user.SID, 'ReadAndExecute', 'ContainerInherit,ObjectInherit', 'None', 'Allow'))
    Set-Acl -LiteralPath $work -AclObject $acl
    foreach ($part in @('deps','temp','evidence')) {
        $directory = Join-Path $work $part
        $partAcl = Get-Acl -LiteralPath $directory
        $partAcl.AddAccessRule([System.Security.AccessControl.FileSystemAccessRule]::new(
            $user.SID, 'Modify', 'ContainerInherit,ObjectInherit', 'None', 'Allow'))
        Set-Acl -LiteralPath $directory -AclObject $partAcl
    }
    $stage = 'supported-credential-launch'
    $credential = [System.Management.Automation.PSCredential]::new(".\$name", $secret)
    $process = Start-Process -FilePath $python -ArgumentList @('-I','-B','standard-user-native-child.py') `
        -WorkingDirectory $work -Credential $credential -LoadUserProfile -PassThru `
        -Environment @{
            # Explicitly propagate the validated hosted execution scope,
            # never rely on a different user's inherited GitHub environment.
            GITHUB_ACTIONS = 'true'
            RUNNER_ENVIRONMENT = 'github-hosted'
            RUNNER_OS = 'Windows'
            RUNNER_ARCH = 'X64'
            GITHUB_REPOSITORY = 'The-Creator-Of-Tech/SKYDIVE'
            GITHUB_REF = 'refs/heads/windows-standard-user-native-preflight-20261229'
            AERO_SYNTHETIC_EXPECTED_SID = $user.SID.Value
            AERO_SYNTHETIC_USER_NAME = $name
            AERO_SYNTHETIC_ROOT = $work
            PYTHONHOME = $null
            PYTHONPATH = $null
            GEMINI_API_KEY = $null
            GOOGLE_API_KEY = $null
            OPENAI_API_KEY = $null
            GH_TOKEN = $null
            GITHUB_TOKEN = $null
        } `
        -RedirectStandardOutput (Join-Path $work 'stdout.private') `
        -RedirectStandardError (Join-Path $work 'stderr.private')
    $result.status = 'CHILD_STARTED: actual standard-user token/desktop not yet verified'
    Save-Receipt
    $stage = 'wait-for-child'
    if (-not $process.WaitForExit(360000)) {
        $result.status = 'BLOCKED: child exceeded 6-minute deadline; no alternate launch attempted'
        $process.Kill()  # exact child only, never process tree or unrelated apps
        $process.WaitForExit(5000) | Out-Null
    } else {
        $childPath = Join-Path $work 'evidence/child-evidence.json'
        if (Test-Path -LiteralPath $childPath -PathType Leaf) {
            if ((Get-Item -LiteralPath $childPath).Length -gt 16384) { throw 'Child receipt oversized.' }
            $raw = Get-Content -LiteralPath $childPath -Raw | ConvertFrom-Json
            # Allow only fixed result enums and boolean compatibility flags.
            $states = @('BLOCKED','PREREQUISITES_VERIFIED','TESTS_COMPLETE')
            if ($raw.status -notin $states) { throw 'Invalid child receipt.' }
            $allowedResults = @('PASS','FAIL','ERROR','SKIP','BLOCKED','NOT_RUN')
            $safeTests = [ordered]@{}
            foreach ($key in @('chrome_search','chrome_marker','notepad_native_save')) {
                $value = $raw.tests.$key
                $safeTests[$key] = if ($value -in $allowedResults) { $value } else { 'BLOCKED' }
            }
            $result.child = [ordered]@{
                status = $raw.status
                synthetic_identity_verified = ($raw.synthetic_identity_verified -eq $true)
                standard_medium_token_verified = ($raw.standard_medium_token_verified -eq $true)
                active_console_default_desktop = ($raw.active_console_default_desktop -eq $true)
                foreground_present = ($raw.foreground_present -eq $true)
                own_profile_verified = ($raw.own_profile_verified -eq $true)
                modern_notepad_package_registered = ($raw.modern_notepad_package_registered -eq $true)
                tests = $safeTests
            }
            $result.status = 'CHILD_EVIDENCE_COLLECTED: review per-test results; not a product pass'
        } else {
            $result.status = 'BLOCKED: supported launch exited without verified child evidence'
        }
    }
} catch {
    # Never print raw exception, credential, profile paths or private logs.
    $result.status = "BLOCKED: $stage failed; no fallback or privilege change attempted"
} finally {
    if ($process -and -not $process.HasExited) {
        try { $process.Kill(); $process.WaitForExit(5000) | Out-Null } catch {}
    }
    if ($credential) { $credential = $null }
    if ($secret) { $secret.Dispose() }
    $cleanupOk = $true
    if ($user) {
        try { Remove-LocalUser -SID $user.SID -ErrorAction Stop } catch { $cleanupOk = $false }
        # Only this newly created synthetic account's unloaded profile.
        try {
            $profiles = @(Get-CimInstance Win32_UserProfile -Filter ("SID='" + $user.SID.Value + "'"))
            foreach ($profile in $profiles) {
                if ($profile.Loaded -or $profile.Special) { $cleanupOk = $false }
                else { Remove-CimInstance -InputObject $profile -ErrorAction Stop }
            }
        } catch { $cleanupOk = $false }
    }
    if ($work) {
        try {
            # Never traverse a junction or symbolic link created in the
            # isolated test folder. Leave uncertain cleanup to VM disposal.
            $rootItem = Get-Item -LiteralPath $work -Force
            $links = @(Get-ChildItem -LiteralPath $work -Recurse -Force -Attributes ReparsePoint -ErrorAction Stop)
            if (($rootItem.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -or $links.Count) {
                $cleanupOk = $false
            } else { Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction Stop }
        } catch { $cleanupOk = $false }
    }
    $result.cleanup = if ($cleanupOk) { 'COMPLETE' } else { 'PARTIAL: disposable runner will be decommissioned' }
    Save-Receipt
    Write-Host $result.status
}
