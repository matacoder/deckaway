param([string]$ScriptPath)

$ErrorActionPreference = 'Stop'
$modules = [IO.Path]::Combine($PSHOME, 'Modules')
$env:PSModulePath = $modules + [IO.Path]::PathSeparator + $env:PSModulePath
foreach ($name in 'Microsoft.PowerShell.Utility', 'Microsoft.PowerShell.Management', 'Microsoft.PowerShell.Security') {
    $manifest = [IO.Path]::Combine($modules, $name, ($name + '.psd1'))
    if ([IO.File]::Exists($manifest)) { Import-Module -Name $manifest -Force }
}
$temporary = Join-Path ([IO.Path]::GetTempPath()) ('deckaway-native-model-test-' + [Guid]::NewGuid().ToString('N'))
$null = [IO.Directory]::CreateDirectory($temporary)
$script:failures = 0
function Check([string]$Name, [bool]$Ok) {
    if ($Ok) { Write-Host "ok   $Name" }
    else { Write-Host "FAIL $Name"; $script:failures++ }
}

try {
    if (-not $ScriptPath) {
        $ScriptPath = Join-Path $temporary 'native-inference.ps1'
        $module = Join-Path $PSScriptRoot '../../integrations/local_windows.py'
        $extract = "import ast,sys,pathlib; module=ast.parse(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')); p=next(ast.literal_eval(n.value) for n in module.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='_SCRIPT' for t in n.targets)); pathlib.Path(sys.argv[2]).write_text(p,encoding='ascii')"
        $python = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $python) { $python = Get-Command python3 -CommandType Application | Select-Object -First 1 }
        & $python.Source -c $extract $module $ScriptPath
        if ($LASTEXITCODE -ne 0) { throw 'Could not extract native PowerShell script' }
    }
    $errors = $null
    [System.Management.Automation.Language.Parser]::ParseFile($ScriptPath, [ref]$null, [ref]$errors) | Out-Null
    if ($errors.Count) { throw ($errors | ForEach-Object { $_.Message }) }
    Check 'native script is ASCII-safe for Windows PowerShell 5.1' ((Get-Content -LiteralPath $ScriptPath -Raw) -notmatch '[^\x00-\x7f]')
    $DeckAwayPayload = $null
    . $ScriptPath

    $unicode = 'C:\model ' + [char]0x03b1 + '\'
    Check 'quotes Unicode arguments with spaces and a trailing backslash' ((Quote-WinArgument $unicode) -ceq ('"' + $unicode + '\"'))
    Check 'quotes literal double quotes without losing existing backslashes' ((Quote-WinArgument 'a\"b') -ceq '"a\\\"b"')
    Check 'accepts ordinary ZIP subfolders' ((Safe-ZipPath 'runtime/dll/lib.dll') -eq 'runtime\dll\lib.dll')
    foreach ($invalid in @('../escape', '/absolute', '\absolute', 'C:\drive', '\\host\unc',
                           'runtime/model.gguf:alternate', 'runtime/NUL.bin', 'runtime/COM1',
                           'runtime/leak. ', 'runtime//lib.dll', 'runtime\..\bad')) {
        $rejected = $false
        try { $null = Safe-ZipPath $invalid } catch { $rejected = $_.Exception.Message -like 'DECKAWAY:*' }
        Check "rejects ZIP path $invalid" $rejected
    }

    $original = Join-Path $temporary 'original.gguf'
    $staged = Join-Path $temporary 'staged.gguf'
    [IO.File]::WriteAllText($original, 'GGUF fixture')
    $sha = (Get-FileHash -LiteralPath $original -Algorithm SHA256).Hash
    $size = (Get-Item -LiteralPath $original).Length
    $inputFile = [IO.File]::Open($original, 'Open', 'Read', 'Read')
    try { Copy-Verified $inputFile $staged @{size=$size;sha256=$sha} 'verify' }
    finally { $inputFile.Dispose() }
    Check 'verified copy preserves original cached bytes' ((Get-FileHash -LiteralPath $staged).Hash -eq $sha -and
          (Get-FileHash -LiteralPath $original).Hash -eq $sha)
    $inputFile = [IO.File]::Open($original, 'Open', 'Read', 'Read')
    $rejected = $false
    try { Copy-Verified $inputFile (Join-Path $temporary 'bad.gguf') @{size=$size;sha256=('0' * 64)} 'verify' }
    catch { $rejected = $_.Exception.Message -like '*SHA-256' }
    finally { $inputFile.Dispose() }
    Check 'pinned checksum failure rejects cache' $rejected

    $progress = Join-Path $temporary 'progress.json'
    Write-NativeText $progress '{"done":1}'
    Write-NativeText $progress '{"done":2}'
    Check 'replaces native progress text atomically' ((Read-NativeJson $progress).done -eq 2)

    $script:listenerOwner = 321
    $script:listenerAddress = '127.0.0.1'
    function Get-NetTCPConnection {
        param($State, $LocalPort, $ErrorAction)
        [pscustomobject]@{LocalAddress=$script:listenerAddress;OwningProcess=$script:listenerOwner}
    }
    $process = [pscustomobject]@{Id=321;HasExited=$false;Handle=1;Killed=$false}
    Add-Member -InputObject $process -MemberType ScriptMethod -Name Kill -Value { $this.Killed = $true }
    Add-Member -InputObject $process -MemberType ScriptMethod -Name WaitForExit -Value { param($Timeout) $true }
    Check 'proves exact native loopback listener ownership' (Owns-WindowsListener $process 8700)
    $script:listenerAddress = '0.0.0.0'
    Check 'fails closed on wildcard listeners' (-not (Owns-WindowsListener $process 8700))
    $script:listenerAddress = '127.0.0.1'
    $script:listenerOwner = 567
    Check 'does not treat another process on the same port as managed' (-not (Owns-WindowsListener $process 8700))
    Stop-OwnedProcess $process
    Check 'stops the captured process handle' $process.Killed

    $exe = Join-Path $temporary 'llama-server.exe'
    $script:foreignProcess = [pscustomobject]@{Id=321;Path=$exe;StartTime=[DateTime]::UtcNow;HasExited=$false;Handle=1}
    function Get-Process {
        param($Id, $Name, $ErrorAction)
        if ($Id) { $script:foreignProcess }
    }
    Write-NativeText (Join-Path $temporary 'process.json') '{"id":321,"started":"1"}'
    Check 'reused PID and different process creation time is never owned' (-not (Owned-Process $temporary $exe))

    if ($env:OS -eq 'Windows_NT' -and $PSVersionTable.PSEdition -eq 'Desktop') {
        Remove-Item Function:Get-NetTCPConnection, Function:Get-Process
        $netModule = [IO.Path]::Combine($modules, 'NetTCPIP', 'NetTCPIP.psd1')
        Import-Module -Name $netModule -Force
        $listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, 0)
        try {
            $listener.Start()
            $port = ([Net.IPEndPoint]$listener.LocalEndpoint).Port
            Check 'Windows reports this test process as owner of its temporary listener' (Owns-WindowsListener (Get-Process -Id $PID) $port)
        } finally { $listener.Stop() }

        $private = Join-Path $temporary 'private'
        New-PrivateFolder $private
        $acl = Get-Acl -LiteralPath $private
        $owner = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        $rules = @($acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
        Check 'managed folder has protected ACL for owner and SYSTEM' ($acl.AreAccessRulesProtected -and
              $rules.Count -eq 2 -and -not ($rules | Where-Object { $_.IdentityReference.Value -notin $owner, 'S-1-5-18' }))
        Write-NativeText (Join-Path $private 'api-key') 'fixture-key'
        $inherited = @((Get-Acl -LiteralPath (Join-Path $private 'api-key')).GetAccessRules(
                       $true, $true, [Security.Principal.SecurityIdentifier]))
        Check 'private key inherits restricted permissions' (-not ($inherited | Where-Object {
              $_.IdentityReference.Value -notin $owner, 'S-1-5-18' }))

        $oldAppData = $env:LOCALAPPDATA
        $env:LOCALAPPDATA = Join-Path $temporary 'local-app-data'
        $null = [IO.Directory]::CreateDirectory($env:LOCALAPPDATA)
        try {
            $releaseID = 'e' * 24
            $releases = Windows-Releases
            $copy = Join-Path $releases $releaseID
            $sibling = Join-Path $releases ('a' * 24)
            New-PrivateFolder $copy
            New-PrivateFolder $sibling
            [IO.File]::WriteAllText((Join-Path $copy 'model.gguf'), 'installed copy')
            $operation = @{action='purge';id=$releaseID;port=0}
            $junction = Join-Path $copy 'outside'
            try {
                $null = New-Item -ItemType Junction -Path $junction -Target $temporary
                $rejected = $false
                try { $null = Run-WindowsOperation $operation }
                catch { $rejected = $_.Exception.Message -like '*reparse point*' }
                Check 'managed purge rejects nested junctions before deleting any files' ($rejected -and
                      [IO.File]::Exists((Join-Path $copy 'model.gguf')))
            } finally {
                if ([IO.Directory]::Exists($junction)) { [IO.Directory]::Delete($junction, $false) }
            }
            Check 'removes only the exact inactive copy and its private data' ((Run-WindowsOperation $operation).removed -and
                  -not [IO.Directory]::Exists($copy) -and [IO.Directory]::Exists($sibling) -and
                  (Get-FileHash -LiteralPath $original).Hash -eq $sha)
            Check 'retries an already removed Windows release safely' ((Run-WindowsOperation $operation).removed)

            $null = Write-WorkerLocator @{port=8123;token=('a' * 64)}
            $null = Write-WorkerLocator @{port=8124;token=('b' * 64)}
            $locator = [IO.Path]::Combine($env:LOCALAPPDATA, 'DeckAway', 'worker', 'model-relay.json')
            $locatorAcl = Get-Acl -LiteralPath $locator
            $locatorRules = @($locatorAcl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]))
            $locatorData = Read-NativeJson $locator
            Check 'worker locator replaces the private file without widening the ACL' (
                  $locatorAcl.GetOwner([Security.Principal.SecurityIdentifier]).Value -eq $owner -and
                  -not ($locatorRules | Where-Object { $_.IdentityReference.Value -notin $owner, 'S-1-5-18' }) -and
                  $locatorData.port -eq 8124 -and $locatorData.token -ceq ('b' * 64))
        } finally { $env:LOCALAPPDATA = $oldAppData }

        Add-Type -AssemblyName System.IO.Compression.FileSystem
        foreach ($entryName in @('safe/file.dll', '../escape', 'file.dll:ads', 'native-link.dll')) {
            $archive = Join-Path $temporary ('fixture-' + [Guid]::NewGuid().ToString('N') + '.zip')
            $zip = [IO.Compression.ZipFile]::Open($archive, 'Create')
            try {
                $entry = $zip.CreateEntry($entryName)
                if ($entryName -eq 'native-link.dll') { $entry.ExternalAttributes = -1610612736 }
                $stream = $entry.Open()
                try { $stream.WriteByte(1) } finally { $stream.Dispose() }
            } finally { $zip.Dispose() }
            $destination = Join-Path $private ([Guid]::NewGuid().ToString('N'))
            $rejected = $false
            try { Expand-PinnedZip @($archive) $destination }
            catch { $rejected = $_.Exception.Message -like 'DECKAWAY:*' }
            Check "extracts only approved ZIP entry $entryName" ($rejected -eq ($entryName -ne 'safe/file.dll'))
            if ($entryName -eq 'safe/file.dll') {
                Check 'approved ZIP entry keeps data' (([IO.File]::ReadAllBytes((Join-Path $destination 'safe\file.dll')))[0] -eq 1)
            }
        }
    }
    if ($script:failures) { throw "$script:failures native local inference checks failed" }
    Write-Host 'all applicable native local inference checks passed'
} finally {
    Remove-Item -LiteralPath $temporary -Force -Recurse
}
