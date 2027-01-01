# DeckAway for Windows 11 x64. Run in Windows PowerShell 5.1 as your own user:
#   irm https://raw.githubusercontent.com/matacoder/deckaway/main/install-windows.ps1 | iex
# Rerun to update. AGENT_DECK_WINDOWS_MODE=wsl selects the legacy WSL installer.
# AGENT_DECK_PORT and AGENT_DECK_LANGUAGE are optional. AGENT_DECK_SOURCE can point to a local checkout.
# Errors are thrown so irm | iex leaves the PowerShell window open.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$env:PSModulePath = [IO.Path]::Combine($PSHOME, 'Modules') + [IO.Path]::PathSeparator + $env:PSModulePath
$AgentDeckScriptRoot = $PSScriptRoot
$DeckAwayDownloads = @{
    Python = @{
        Name = 'Python 3.12.10 embeddable ZIP'
        Urls = @('https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip')
        Bytes = 11133606
        Sha256 = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'
    }
    Psmux = @{
        Name = 'psmux 3.4.0 Windows x64 ZIP'
        Urls = @('https://github.com/psmux/psmux/releases/download/v3.4.0/psmux-v3.4.0-windows-x64.zip')
        Bytes = 10003482
        Sha256 = 'a66b6be7c13c6fa0dc3660a267b9e34eaa91a4eb7f07fbd55a0468018bd0f721'
    }
}
# The main server and a listed tier 1 mirror avoid depending on the geo redirector.
$DeckAwayTerminalMirrors = @(
    'https://repo.msys2.org/mingw/ucrt64/'
    'https://mirror.umd.edu/msys2/mingw/ucrt64/'
    'https://mirror.msys2.org/mingw/ucrt64/'
)
# Only extract the native OpenSSL build and its PE imports from these UCRT packages.
$DeckAwayTerminal = @(
    @{
        Package = 'ttyd-1.7.7-1'
        Bytes = 457817
        Sha256 = '181c9d32c29be451a3c856fb187cc005458c5e0b42259b06c5968960042d9e42'
        Files = @('ttyd.exe')
    }
    @{
        Package = 'openssl-3.6.5-1'
        Bytes = 8297898
        Sha256 = '773e021ebad83f14b5c103db467411e8ff064663e1c7e7f730e2be72f4117064'
        Files = @('libcrypto-3-x64.dll', 'libssl-3-x64.dll')
    }
    @{
        Package = 'libuv-1.53.0-1'
        Bytes = 226846
        Sha256 = '5a89b3afb8ce3a2a6e64704f7fe2ffbf57e1fc88d6033b8dae09a4c74328bcbb'
        Files = @('libuv-1.dll')
    }
    @{
        Package = 'json-c-0.19-2'
        Bytes = 111706
        Sha256 = 'e209dfd2e0955a9ab22bf394b13d477b2d24ae2660327e3981651efd464be0d5'
        Files = @('libjson-c-5.dll')
    }
    @{
        Package = 'zlib-1.4-2'
        Bytes = 889083
        Sha256 = '172541cf5e2391a402f092104988699b0163129d22be1d6b4b201bfb84af6fcf'
        Files = @('zlib1.dll')
    }
)

function Get-DeckAwayDownload($Asset, [string]$Destination) {
    $failures = New-Object 'System.Collections.Generic.List[string]'
    foreach ($url in $Asset.Urls) {
        $sourceHost = ([uri]$url).Host
        Write-Host "Downloading $($Asset.Name) from $sourceHost..."
        try {
            Invoke-WebRequest -Uri $url -OutFile $Destination -UseBasicParsing -TimeoutSec 180 -ErrorAction Stop
            if ((Get-Item -LiteralPath $Destination).Length -eq $Asset.Bytes -and
                (Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash -eq $Asset.Sha256) {
                return
            }
            $reason = 'size or SHA-256 mismatch'
        } catch {
            # PowerShell can put an entire remote HTML error page in ErrorDetails.
            $reason = $_.Exception.GetType().Name
        }
        $failures.Add("$sourceHost ($reason)")
        [IO.File]::Delete($Destination)
    }
    throw "Could not download verified $($Asset.Name) ($($failures -join ', '))."
}

function Assert-DeckAwayDirectory([string]$Path) {
    $item = Get-Item -Force -LiteralPath $Path
    if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "DeckAway needs a regular directory at $Path."
    }
}

function Assert-DeckAwayOwned([string]$Path, [Security.Principal.SecurityIdentifier]$Sid) {
    $item = Get-Item -Force -LiteralPath $Path
    $acl = Get-Acl -LiteralPath $Path
    $owner = $acl.GetOwner([Security.Principal.SecurityIdentifier])
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $owner -ne $Sid) {
        throw "Use a regular path that belongs to your account ($Path)."
    }
}

function Protect-DeckAwayDirectory([string]$Path, [Security.Principal.SecurityIdentifier]$Sid) {
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $acl.SetOwner($Sid)
    $acl.SetAccessRuleProtection($true, $false)
    $rule = New-Object Security.AccessControl.FileSystemAccessRule(
        $Sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
    $acl.AddAccessRule($rule)
    if (Get-Item -Force -LiteralPath $Path -ErrorAction SilentlyContinue) {
        Assert-DeckAwayDirectory $Path
        Assert-DeckAwayOwned $Path $Sid
        Set-Acl -LiteralPath $Path -AclObject $acl
    } else {
        # An elevated token can otherwise make Administrators the default owner.
        [IO.Directory]::CreateDirectory($Path, $acl) | Out-Null
        Assert-DeckAwayDirectory $Path
        Assert-DeckAwayOwned $Path $Sid
    }
}

function Set-DeckAwaySettingsOwner([string]$Path, $Identity) {
    $item = Get-Item -Force -LiteralPath $Path
    if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'The DeckAway settings file is not an ordinary file.'
    }
    $acl = Get-Acl -LiteralPath $Path
    $owner = $acl.GetOwner([Security.Principal.SecurityIdentifier])
    if ($owner -eq $Identity.User) { return }
    if ($owner -ne $Identity.Owner) { throw 'The DeckAway settings file belongs to a different user.' }
    $acl.SetOwner($Identity.User)
    Set-Acl -LiteralPath $Path -AclObject $acl
    Assert-DeckAwayOwned $Path $Identity.User
}

function Set-DeckAwayConfigOwner([string]$Config, $Identity) {
    # What an elevated installer creates belongs to Administrators, and the panel's limited task cannot read it.
    # The folder itself was checked and closed to others before, so only our own files are in it.
    # Windows voids the rights given to OWNER RIGHTS when the owner changes, so they are inherited from the folder anew.
    $icacls = Join-Path $env:SystemRoot 'System32\icacls.exe'
    & $icacls $Config /setowner "*$($Identity.User.Value)" /T /L /C /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "DeckAway could not give $Config to your account." }
    & $icacls (Join-Path $Config '*') /reset /T /L /C /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "DeckAway could not open $Config to your account." }
}

function Assert-DeckAwaySource([string]$Path, [Security.Principal.SecurityIdentifier]$Sid) {
    Assert-DeckAwayOwned $Path $Sid
    $rights = [Security.AccessControl.FileSystemRights]
    $writes = $rights::Write -bor $rights::Delete -bor $rights::DeleteSubdirectoriesAndFiles -bor
              $rights::ChangePermissions -bor $rights::TakeOwnership
    $allowed = @($Sid.Value, 'S-1-5-18', 'S-1-5-32-544')
    $acl = Get-Acl -LiteralPath $Path
    foreach ($rule in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
        if ($rule.AccessControlType -eq 'Allow' -and ($rule.FileSystemRights -band $writes) -and
            ($rule.IdentityReference.Value -notin $allowed)) {
            throw "Another account can write to the local source path $Path."
        }
    }
}

function Copy-DeckAwaySource([string]$Source, [string]$Target, [Security.Principal.SecurityIdentifier]$Sid) {
    Assert-DeckAwayDirectory $Source
    Assert-DeckAwaySource $Source $Sid
    foreach ($name in @('panel', 'integrations', 'locales')) {
        $folder = Join-Path $Source $name
        Assert-DeckAwayDirectory $folder
        Assert-DeckAwaySource $folder $Sid
        $destination = Join-Path $Target $name
        [IO.Directory]::CreateDirectory($destination) | Out-Null
        foreach ($entry in Get-ChildItem -LiteralPath $folder -File) {
            if ($entry.Name -notmatch '^[A-Za-z0-9_][A-Za-z0-9_.-]*\.(py|html|json|png|webmanifest)$' -and
                ($name -ne 'panel' -or $entry.Name -ne 'VERSION')) { continue }
            Assert-DeckAwaySource $entry.FullName $Sid
            [IO.File]::Copy($entry.FullName, (Join-Path $destination $entry.Name))
        }
    }
}

function Expand-DeckAwaySource([string]$Zip, [string]$Target) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($Zip)
    try {
        $total = 0
        foreach ($entry in $archive.Entries) {
            if ($entry.FullName -notmatch '^[^/]+/(panel|integrations|locales)/([A-Za-z0-9_][A-Za-z0-9_.-]*\.(py|html|json|png|webmanifest)|VERSION)$') {
                continue
            }
            $folder = Join-Path $Target $Matches[1]
            $file = Join-Path $folder $Matches[2]
            $total += $entry.Length
            if ($entry.Length -gt 16MB -or $total -gt 32MB) { throw 'The DeckAway source archive is too large.' }
            [IO.Directory]::CreateDirectory($folder) | Out-Null
            # Extract the allowlisted file as data, even when a zip entry has symlink attributes.
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $file, $false)
        }
    } finally {
        $archive.Dispose()
    }
}

function Install-DeckAwayTerminal([string]$Target, [string]$Binary) {
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    if (-not (Test-Path -LiteralPath $tar -PathType Leaf)) { throw 'The Windows tar.exe command is unavailable.' }
    foreach ($asset in $DeckAwayTerminal) {
        $package = 'mingw-w64-ucrt-x86_64-' + $asset.Package + '-any.pkg.tar.zst'
        $archive = Join-Path $Target $package
        $download = @{
            Name = $package
            Urls = @($DeckAwayTerminalMirrors | ForEach-Object { $_ + $package })
            Bytes = $asset.Bytes
            Sha256 = $asset.Sha256
        }
        Get-DeckAwayDownload $download $archive
        $members = @($asset.Files | ForEach-Object { 'ucrt64/bin/' + $_ })
        & $tar -x -f $archive -C $Binary --strip-components 2 @members
        if ($LASTEXITCODE -ne 0) { throw "Could not extract the pinned $($asset.Package) package." }
        foreach ($file in $asset.Files) {
            $entry = Get-Item -LiteralPath (Join-Path $Binary $file)
            if ($entry.PSIsContainer -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw "The terminal runtime contains an unexpected file ($file)."
            }
        }
        Remove-Item -LiteralPath $archive
    }
}

function Install-DeckAwayRuntime([string]$Target) {
    $binary = Join-Path $Target 'bin'
    $python = Join-Path $Target 'python'
    [IO.Directory]::CreateDirectory($binary) | Out-Null
    [IO.Directory]::CreateDirectory($python) | Out-Null
    $pyZip = Join-Path $Target 'python.zip'
    $muxZip = Join-Path $Target 'psmux.zip'
    $muxDir = Join-Path $Target 'psmux-extract'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    Get-DeckAwayDownload $DeckAwayDownloads.Python $pyZip
    [IO.Compression.ZipFile]::ExtractToDirectory($pyZip, $python)
    # Embedded Python uses only these application-relative search paths and the standard library.
    Set-Content -LiteralPath (Join-Path $python 'python312._pth') -Encoding ASCII -Value @(
        'python312.zip', '.', '..', '..\panel')
    Get-DeckAwayDownload $DeckAwayDownloads.Psmux $muxZip
    [IO.Compression.ZipFile]::ExtractToDirectory($muxZip, $muxDir)
    $mux = @(Get-ChildItem -LiteralPath $muxDir -Recurse -File -Filter 'psmux.exe')
    if ($mux.Count -ne 1) { throw 'The verified psmux package did not contain the expected executable.' }
    [IO.File]::Copy($mux[0].FullName, (Join-Path $binary 'psmux.exe'))
    Install-DeckAwayTerminal $Target $binary
    Remove-Item -LiteralPath $pyZip, $muxZip
    Remove-Item -LiteralPath $muxDir -Recurse -Force
}

function Get-DeckAwayTailnetAddress {
    $cli = Get-Command tailscale.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $path = if ($cli) { $cli.Source } else { Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe' }
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw 'Install Tailscale and connect this Windows computer to your tailnet, then rerun the DeckAway installer.'
    }
    foreach ($line in (& $path ip -4)) {
        $value = $line.Trim()
        $ip = $null
        if ([Net.IPAddress]::TryParse($value, [ref]$ip) -and $ip.AddressFamily -eq 'InterNetwork') {
            $bytes = $ip.GetAddressBytes()
            if ($bytes[0] -eq 100 -and $bytes[1] -ge 64 -and $bytes[1] -le 127) { return $ip.ToString() }
        }
    }
    throw 'Connect Tailscale and rerun the DeckAway installer.'
}

function Get-DeckAwayFirewallScope([uri]$Url, [string]$Adapter, [string]$Profile) {
    if (-not $Adapter -or $Profile -notin @('Domain','Private','Public')) {
        throw 'Could not identify the network profile of the Tailscale adapter.'
    }
    return @{
        InterfaceAlias = $Adapter
        Profile = $Profile
        LocalAddress = $Url.Host
        LocalPort = $Url.Port
        RemoteAddress = '100.64.0.0/10'
        Direction = 'Inbound'
        Protocol = 'TCP'
        Action = 'Allow'
        Enabled = 'True'
    }
}

function Add-DeckAwayFirewall([uri]$Url, $Identity) {
    if ($env:AGENT_DECK_WINDOWS_FIREWALL -ne '1' -or
        -not ([Security.Principal.WindowsPrincipal]$Identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        Write-Host 'If another tailnet device cannot reach this address, rerun with AGENT_DECK_WINDOWS_FIREWALL=1 in administrator PowerShell.'
        return
    }
    try {
        $adapter = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $Url.Host | Select-Object -First 1
        $profile = Get-NetConnectionProfile -InterfaceIndex $adapter.InterfaceIndex | Select-Object -First 1
        $category = if ($profile.NetworkCategory -eq 'DomainAuthenticated') { 'Domain' } else { [string]$profile.NetworkCategory }
        $scope = Get-DeckAwayFirewallScope $Url $adapter.InterfaceAlias $category
        $name = 'DeckAway-Native-' + $Identity.User.Value
        $description = 'Managed by the DeckAway native Windows installer.'
        $rule = @(Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue)
        if ($rule.Count -gt 1 -or ($rule.Count -eq 1 -and $rule[0].Description -ne $description)) {
            throw 'A firewall rule with this name belongs to another application.'
        }
        if ($rule.Count -eq 1) {
            Set-NetFirewallRule -Name $name @scope
        } else {
            New-NetFirewallRule -Name $name -DisplayName 'DeckAway Native on Tailscale' -Description $description @scope | Out-Null
        }
    } catch {
        Write-Warning ('The Tailscale-only DeckAway firewall rule could not be saved (' + $_.Exception.GetType().Name + '). Check the adapter profile and firewall policy.')
    }
}

function Wait-DeckAwayReady([string]$Address, [int]$Port, [string]$Root, [string]$Config) {
    $marker = Join-Path $Config 'native-ready.json'
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    while ([DateTime]::UtcNow -lt $deadline) {
        try {
            $status = Get-Content -Raw -LiteralPath $marker | ConvertFrom-Json
            if ($status.root -eq $Root -and $status.port -eq $Port -and (Get-Process -Id $status.pid -ErrorAction Stop)) {
                $hello = Invoke-RestMethod -UseBasicParsing -TimeoutSec 3 -Uri "http://${Address}:${Port}/api/hello"
                if ($hello.app -eq 'away-deck' -and $hello.id) { return }
            }
        } catch {
            # The panel has not yet bound its address or published the new marker.
        }
        Start-Sleep -Milliseconds 500
    }
    throw "DeckAway did not start on ${Address}:${Port}. Check $(Join-Path $Config 'native.log')."
}

function Register-DeckAway([string]$Root, [string]$Address, [string]$Config, $Identity) {
    $sid = $Identity.User
    $task = 'DeckAway Native ' + $sid.Value
    $settingsPath = Join-Path $Config 'native.env'
    $old = Get-ScheduledTask -TaskName $task -TaskPath '\' -ErrorAction SilentlyContinue
    $oldTask = $null
    $oldSettings = $null
    if (Test-Path -LiteralPath $settingsPath) {
        Set-DeckAwaySettingsOwner $settingsPath $Identity  # An elevated run that went back left its own copy.
        Assert-DeckAwayOwned $settingsPath $sid
        $oldSettings = [IO.File]::ReadAllBytes($settingsPath)
    }
    if ($old) {
        $versions = [IO.Path]::GetFullPath((Split-Path -Parent $Root)).TrimEnd('\') + '\'
        if ($old.Actions.Count -ne 1 -or
            -not $old.Actions[0].Execute.StartsWith($versions, [StringComparison]::OrdinalIgnoreCase) -or
            $old.Actions[0].Arguments -ne '-m integrations.windows_native run') {
            throw "The scheduled task $task belongs to another application."
        }
        $principal = $old.Principal.UserId
        if ($principal -ne $sid.Value -and $principal -ne $Identity.Name) {
            throw "The scheduled task $task belongs to a different user."
        }
        $oldTask = Export-ScheduledTask -TaskName $task -TaskPath '\'
    }
    $python = Join-Path $Root 'python\python.exe'
    $pythonw = Join-Path $Root 'python\pythonw.exe'
    $configure = @('-m', 'integrations.windows_native', 'configure', $Address)
    if ($env:AGENT_DECK_PORT) { $configure += @('--port', $env:AGENT_DECK_PORT) }
    if ($env:AGENT_DECK_LANGUAGE) { $configure += @('--language', $env:AGENT_DECK_LANGUAGE) }
    $port = & $python @configure
    if ($LASTEXITCODE -ne 0 -or $port -notmatch '^\d{4,5}$') { throw 'DeckAway could not save the native settings.' }
    $switched = $false
    try {
        Set-DeckAwaySettingsOwner $settingsPath $Identity
        Set-DeckAwayConfigOwner $Config $Identity
        $action = New-ScheduledTaskAction -Execute $pythonw -Argument '-m integrations.windows_native run' -WorkingDirectory $Root
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $Identity.Name
        $principal = New-ScheduledTaskPrincipal -UserId $Identity.Name -LogonType Interactive -RunLevel Limited
        $options = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        if ($old -and $old.State -eq 'Running') { Stop-ScheduledTask -TaskName $task -TaskPath '\' }
        Register-ScheduledTask -TaskName $task -TaskPath '\' -Action $action -Principal $principal -Trigger $trigger -Settings $options -Force | Out-Null
        $switched = $true
        Start-ScheduledTask -TaskName $task -TaskPath '\'
        Wait-DeckAwayReady $Address ([int]$port) $Root $Config
    } catch {
        if ($switched) { Stop-ScheduledTask -TaskName $task -TaskPath '\' -ErrorAction SilentlyContinue }
        if ($oldSettings) {
            $temporary = Join-Path $Config ('native-env-' + [Guid]::NewGuid().ToString('N'))
            [IO.File]::WriteAllBytes($temporary, $oldSettings)
            [IO.File]::Replace($temporary, $settingsPath, [NullString]::Value)
        }
        if ($oldTask) {
            Register-ScheduledTask -TaskName $task -TaskPath '\' -Xml $oldTask -Force | Out-Null
            Start-ScheduledTask -TaskName $task -TaskPath '\'
        } elseif ($switched) {
            Unregister-ScheduledTask -TaskName $task -TaskPath '\' -Confirm:$false
        }
        throw
    }
    return "http://${Address}:${port}"
}

function Install-DeckAwayNative {
    $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    if ([Environment]::OSVersion.Version.Build -lt 22000 -or $arch -ne 'AMD64') {
        throw 'DeckAway native needs Windows 11 x64.'
    }
    $address = Get-DeckAwayTailnetAddress
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $sid = $identity.User
    Assert-DeckAwayDirectory $env:LOCALAPPDATA
    Assert-DeckAwayDirectory $env:USERPROFILE
    $app = Join-Path $env:LOCALAPPDATA 'DeckAway'
    [IO.Directory]::CreateDirectory($app) | Out-Null
    Assert-DeckAwayDirectory $app
    $versions = Join-Path $app 'versions'
    Protect-DeckAwayDirectory $versions $sid
    $configParent = Join-Path $env:USERPROFILE '.config'
    [IO.Directory]::CreateDirectory($configParent) | Out-Null
    Assert-DeckAwayDirectory $configParent
    $config = Join-Path $configParent 'cc-panel'
    Protect-DeckAwayDirectory $config $sid
    $lock = [IO.File]::Open((Join-Path $config 'native-install.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    try {
        $candidate = Join-Path $versions ('app-' + [Guid]::NewGuid().ToString('N'))
        [IO.Directory]::CreateDirectory($candidate) | Out-Null
        $source = $env:AGENT_DECK_SOURCE
        if (-not $source -and $AgentDeckScriptRoot -and (Test-Path -LiteralPath (Join-Path $AgentDeckScriptRoot 'panel\VERSION'))) {
            $source = $AgentDeckScriptRoot
        }
        if ($source) {
            Copy-DeckAwaySource ([IO.Path]::GetFullPath($source)) $candidate $sid
        } else {
            $archive = Join-Path $candidate 'source.zip'
            Invoke-WebRequest -Uri 'https://codeload.github.com/matacoder/deckaway/zip/refs/heads/main' -OutFile $archive -UseBasicParsing -TimeoutSec 120
            if ((Get-Item -LiteralPath $archive).Length -gt 32MB) { throw 'The DeckAway source archive is too large.' }
            Expand-DeckAwaySource $archive $candidate
            Remove-Item -LiteralPath $archive
        }
        Write-Host 'Installing DeckAway Windows runtime...'
        Install-DeckAwayRuntime $candidate
        $python = Join-Path $candidate 'python\python.exe'
        & $python -m integrations.windows_native verify
        if ($LASTEXITCODE -ne 0) { throw 'DeckAway could not verify the staged runtime.' }
        $url = Register-DeckAway $candidate $address $config $identity
        Write-Host "DeckAway is running at $url"
        Add-DeckAwayFirewall $url $identity
        Write-Host 'To show this installation''s login and password, run:'
        Write-Host 'Get-Content -LiteralPath (Join-Path $env:USERPROFILE ''.config/cc-panel/native.env'') | Select-String ''^PANEL_(USER|PASSWORD)='''
    } finally {
        $lock.Dispose()
    }
}

if (-not $env:AGENT_DECK_NO_MAIN) {
    if ($env:AGENT_DECK_WINDOWS_MODE -eq 'wsl') {
        if ($AgentDeckScriptRoot -and (Test-Path -LiteralPath (Join-Path $AgentDeckScriptRoot 'install-windows-wsl.ps1'))) {
            & (Join-Path $AgentDeckScriptRoot 'install-windows-wsl.ps1')
        } else {
            Invoke-Expression (Invoke-RestMethod -Uri 'https://raw.githubusercontent.com/matacoder/deckaway/main/install-windows-wsl.ps1')
        }
    } elseif (-not $env:AGENT_DECK_WINDOWS_MODE -or $env:AGENT_DECK_WINDOWS_MODE -eq 'native') {
        Install-DeckAwayNative
    } else {
        throw 'AGENT_DECK_WINDOWS_MODE must be native or wsl.'
    }
}
