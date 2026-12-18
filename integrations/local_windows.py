"""Windows-native local inference, with the same manager interface for WSL hosts."""
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import threading
import time

from .local_inference import InferenceError, LocalInference, LOOPBACK, RELEASE_ID, has_model, model_request, valid_retirement
from .local_recipes import get_recipe
from .local_basalt import GATE, SCRIPT as BASALT_SCRIPT
from .local_seppia import SCRIPT as SEPPIA_SCRIPT
from .local_strata import PATCHER, SCRIPT as STRATA_SCRIPT
from .windows import Windows, encoded, interop
from .windows_inventory import inventory

MIN_FREE_MIB = 21000
GPU_BUSY = 'The Windows GPU needs 21,000 MiB free. Stop other GPU workloads or use the model already running'

# Only this short bootstrap goes in Windows' command line. Script and arguments stay on stdin,
# including Unicode paths and any data used for an internal probe.
_BOOTSTRAP = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = $WarningPreference = $VerbosePreference = 'SilentlyContinue'
$modules = [IO.Path]::Combine($PSHOME, 'Modules')
$env:PSModulePath = $modules + [IO.Path]::PathSeparator + $env:PSModulePath
try {
    $utility = [IO.Path]::Combine($modules, 'Microsoft.PowerShell.Utility', 'Microsoft.PowerShell.Utility.psd1')
    Import-Module -Name $utility -Force
    [Console]::InputEncoding = [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
    $framing = [Console]::In.ReadToEnd() | ConvertFrom-Json
    $DeckAwayPayload = $framing.payload
    $result = & ([ScriptBlock]::Create($framing.script))
    [Console]::WriteLine(($result | ConvertTo-Json -Depth 20 -Compress))
} catch {
    $message = [string]$_.Exception.Message
    if ($message.StartsWith('DECKAWAY:')) { $message = $message.Substring(9) }
    else {
        # The innermost type and the function name it failed in (never the error text, which may carry paths).
        $inner = $_.Exception
        while ($inner.InnerException) { $inner = $inner.InnerException }
        $where = if ([string]$_.ScriptStackTrace -match '^at ([A-Za-z-]+)') { ', ' + $Matches[1] } else { '' }
        $message = 'Windows local inference failed (' + $inner.GetType().Name + $where + ')'
    }
    [Console]::WriteLine((@{error=$message} | ConvertTo-Json -Compress))
}
"""


def reusable(recipe, candidates):
    """Paths of model files found on the computer that may be this recipe's: the same name and size.
    Windows checks each by SHA-256 before using it."""
    model = recipe['model']
    wanted = [*model.get('files', []), *([model['patch']['file']] if model.get('patch') else []),
              *([model['build']['source'], model['build']['base']] if model.get('build') else [])]
    return {item['name']: [found['path'] for found in candidates
                           if found.get('size') == item['size'] and str(found.get('name', '')).lower() == item['name'].lower()][:4]
            for item in wanted}


def native_windows():
    return os.name == 'nt'


def invoke(script, payload, timeout=18, windows=None):
    windows = windows if windows is not None else Windows()
    env = dict(os.environ)
    if native_windows():
        root = Path(env.get('SystemRoot', 'C:\\Windows'))
        system = root / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
        program = str(system) if system.is_file() else shutil.which('powershell.exe')
    else:
        program = windows.program()
        if program:
            windows.status()
            with windows.lock:
                socket = windows.socket
            env.update({'WSL_INTEROP': socket} if socket and os.path.exists(socket) else interop())
    if not program:
        raise InferenceError('Windows PowerShell could not be started. Check Windows or rerun the DeckAway Windows installer')
    command = [program, '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded(_BOOTSTRAP)]
    data = json.dumps({'script': script, 'payload': payload}, ensure_ascii=True)
    try:
        done = windows.run(command, input=data, capture_output=True, text=True, encoding='utf-8', errors='replace',
                           timeout=timeout, env=env)
        response = json.loads(done.stdout.lstrip('\ufeff')) if done.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise InferenceError(f'Windows PowerShell local inference failed ({type(error).__name__})') from None
    if not isinstance(response, dict):
        raise InferenceError('Windows PowerShell did not return a local inference result')
    if response.get('error'):
        raise InferenceError(response['error'])
    return response


def unshadowed(port):
    if native_windows():
        return True
    # A WSL listener on this port can take precedence over the Windows mirrored listener.
    # Never hand a model credential or a session request to that listener.
    try:
        for table in ('/proc/net/tcp', '/proc/net/tcp6'):
            with open(table) as stream:
                next(stream, None)
                for line in stream:
                    fields = line.split()
                    if len(fields) > 3 and fields[3] == '0A' and int(fields[1].split(':')[1], 16) == port:
                        return False
    except (OSError, ValueError, IndexError):
        return False
    return True


_SCRIPT = r"""
function Assert-Ordinary([string]$Path) {
    if (Test-Path -LiteralPath $Path) {
        $item = Get-Item -LiteralPath $Path -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'DECKAWAY:The Windows inference directory contains a reparse point'
        }
    }
}

function New-PrivateFolder([string]$Path) {
    Assert-Ordinary $Path
    $owner = [Security.Principal.WindowsIdentity]::GetCurrent().User
    $system = New-Object Security.Principal.SecurityIdentifier 'S-1-5-18'
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $acl.SetOwner($owner)
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($sid in @($owner, $system) | Select-Object -Unique) {
        $rule = New-Object Security.AccessControl.FileSystemAccessRule(
            $sid, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow')
        $acl.AddAccessRule($rule)
    }
    if (-not [IO.Directory]::Exists($Path)) { $null = [IO.Directory]::CreateDirectory($Path, $acl) }
    else { [IO.Directory]::SetAccessControl($Path, $acl) }
}

function Windows-Releases([switch]$ExistingOnly) {
    if (-not $env:LOCALAPPDATA) { throw 'DECKAWAY:Windows LOCALAPPDATA is unavailable' }
    Assert-Ordinary $env:LOCALAPPDATA
    $deck = Join-Path $env:LOCALAPPDATA 'DeckAway'
    Assert-Ordinary $deck
    $root = Join-Path $deck 'inference'
    $releases = Join-Path $root 'releases'
    if ($ExistingOnly) {
        Assert-Ordinary $root
        Assert-Ordinary $releases
    } else {
        $null = [IO.Directory]::CreateDirectory($deck)
        New-PrivateFolder $root
        Assert-Ordinary $releases
        $null = [IO.Directory]::CreateDirectory($releases)
    }
    return $releases
}

function Assert-PrivatePath([string]$Path, [bool]$Directory, [bool]$RequireOwner) {
    $item = Get-Item -LiteralPath $Path -Force
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $sidType = [Security.Principal.SecurityIdentifier]
    $acl = Get-Acl -LiteralPath $Path
    if ($item.PSIsContainer -ne $Directory -or $item.Attributes -band [IO.FileAttributes]::ReparsePoint -or
        ($RequireOwner -and $acl.GetOwner($sidType).Value -ne $user)) {
        throw 'DECKAWAY:DeckAway storage must be owner-private and must not contain reparse points'
    }
    foreach ($rule in $acl.GetAccessRules($true, $true, $sidType)) {
        if ($rule.AccessControlType -eq 'Allow' -and $rule.IdentityReference.Value -notin @($user, 'S-1-5-18')) {
            throw 'DECKAWAY:DeckAway storage must be owner-private and must not contain reparse points'
        }
    }
}

function Remove-ReleaseTree([string]$Path, [bool]$Delete) {
    foreach ($entry in [IO.Directory]::EnumerateFileSystemEntries($Path)) {
        $attributes = [IO.File]::GetAttributes($entry)
        if ($attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'DECKAWAY:The managed release directory contains a reparse point'
        }
        if ($attributes -band [IO.FileAttributes]::Directory) {
            Assert-PrivatePath $entry $true $false
            Remove-ReleaseTree $entry $Delete
        } elseif ($Delete) {
            Remove-Item -LiteralPath $entry -Force
        }
    }
    if ($Delete) { [IO.Directory]::Delete($Path, $false) }
}

function Remove-NativeRelease($Data, [string]$Releases, [string]$Folder) {
    try { $null = Get-Item -LiteralPath $Folder -Force -ErrorAction Stop }
    catch [System.Management.Automation.ItemNotFoundException] { return @{removed=$true} }
    Assert-PrivatePath ([IO.Path]::GetDirectoryName($Releases)) $true $true
    Assert-PrivatePath $Releases $true $false
    Assert-PrivatePath $Folder $true $true
    if ((Release-Engine $Folder) -ne 'llama') {
        if ((Release-Processes $Folder).Count) { throw 'DECKAWAY:The managed release process is still running' }
    } else {
        $exe = Native-Exe $Folder
        if (Owned-Process $Folder $exe) { throw 'DECKAWAY:The managed release process is still running' }
    }
    Remove-ReleaseTree $Folder $false
    if ($Data.action -eq 'purge') { Remove-ReleaseTree $Folder $true }
    return @{removed=$true}
}

function Write-NativeText([string]$Path, [string]$Text) {
    Assert-Ordinary $Path
    $temporary = $Path + '.' + [Guid]::NewGuid().ToString('N')
    try {
        $stream = [IO.File]::Open($temporary, 'CreateNew', 'Write', 'None')
        try {
            $bytes = [Text.Encoding]::UTF8.GetBytes($Text)
            $stream.Write($bytes, 0, $bytes.Length)
            $stream.Flush($true)
        } finally { $stream.Dispose() }
        if ([IO.File]::Exists($Path)) { [IO.File]::Replace($temporary, $Path, [NullString]::Value) }
        else { [IO.File]::Move($temporary, $Path) }
    } finally { [IO.File]::Delete($temporary) }
}

function Write-WorkerLocator($Data) {
    if ($Data.port -isnot [int] -or $Data.port -lt 1 -or $Data.port -gt 65535 -or
        $Data.token -cnotmatch '^[a-f0-9]{64}$' -or -not $env:LOCALAPPDATA) {
        throw 'DECKAWAY:Invalid local worker relay locator'
    }
    Assert-Ordinary $env:LOCALAPPDATA
    $deck = Join-Path $env:LOCALAPPDATA 'DeckAway'
    Assert-Ordinary $deck
    $null = [IO.Directory]::CreateDirectory($deck)
    $folder = Join-Path $deck 'worker'
    Assert-Ordinary $folder
    if (-not (Test-Path -LiteralPath $folder)) { New-PrivateFolder $folder }
    Assert-PrivatePath $folder $true $true
    $path = Join-Path $folder 'model-relay.json'
    Assert-Ordinary $path
    if (Test-Path -LiteralPath $path) { Assert-PrivatePath $path $false $true }
    Write-NativeText $path (@{port=$Data.port;token=$Data.token} | ConvertTo-Json -Compress)
    $acl = Get-Acl -LiteralPath $path
    $acl.SetOwner([Security.Principal.WindowsIdentity]::GetCurrent().User)
    [IO.File]::SetAccessControl($path, $acl)
    Assert-PrivatePath $path $false $true
    return @{ready=$true}
}

function Read-NativeJson([string]$Path) {
    Assert-Ordinary $Path
    if ([IO.File]::Exists($Path)) {
        # A progress reader must allow the installer to replace the previous update.
        $stream = [IO.File]::Open($Path, 'Open', 'Read', 'ReadWrite, Delete')
        try {
            $reader = [IO.StreamReader]::new($stream, [Text.Encoding]::UTF8, $true)
            try { return $reader.ReadToEnd() | ConvertFrom-Json }
            finally { $reader.Dispose() }
        } finally { $stream.Dispose() }
    }
}

function Write-NativeProgress([string]$Phase, [long]$Done = 0, [long]$Total = 0) {
    if ($script:ProgressPath) {
        Write-NativeText $script:ProgressPath (@{phase=$Phase; done=$Done; total=$Total} | ConvertTo-Json -Compress)
    }
}

function Copy-Verified([IO.Stream]$Source, [string]$Destination, $Artifact, [string]$Phase) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $output = [IO.File]::Open($Destination, 'CreateNew', 'Write', 'None')
    $buffer = New-Object byte[] (1024 * 1024)
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $last = 0
    $done = 0L
    try {
        while (($count = $Source.Read($buffer, 0, $buffer.Length)) -gt 0) {
            $done += $count
            if ($done -gt [long]$Artifact.size -or $timer.Elapsed.TotalHours -gt 8) {
                throw 'DECKAWAY:The Windows artifact exceeded its pinned size or time limit'
            }
            $null = $sha.TransformBlock($buffer, 0, $count, $buffer, 0)
            $output.Write($buffer, 0, $count)
            if ($timer.ElapsedMilliseconds - $last -ge 500) {
                $last = $timer.ElapsedMilliseconds
                Write-NativeProgress $Phase $done $Artifact.size
            }
        }
        $null = $sha.TransformFinalBlock($buffer, 0, 0)
        $digest = ([BitConverter]::ToString($sha.Hash)).Replace('-', '')
        if ($done -ne [long]$Artifact.size -or $digest -ine $Artifact.sha256) {
            throw 'DECKAWAY:The Windows file does not match the pinned size and SHA-256'
        }
        $output.Flush($true)
        Write-NativeProgress $Phase $done $Artifact.size
    } finally {
        $output.Dispose()
        $sha.Dispose()
    }
}

function Open-Download([uri]$Uri) {
    for ($redirect = 0; $redirect -lt 8; $redirect++) {
        if ($Uri.Scheme -ne 'https' -or $Uri.UserInfo) { throw 'DECKAWAY:Windows managed downloads require HTTPS' }
        $request = [Net.HttpWebRequest]::CreateHttp($Uri)
        $request.AllowAutoRedirect = $false
        $request.UserAgent = 'DeckAway'
        $request.Timeout = $request.ReadWriteTimeout = 25000
        $reply = $request.GetResponse()
        if ([int]$reply.StatusCode -ge 300 -and [int]$reply.StatusCode -lt 400) {
            try { $Uri = New-Object Uri($Uri, $reply.Headers['Location']) }
            finally { $reply.Close() }
        } else { return $reply }
    }
    throw 'DECKAWAY:The Windows download exceeded the redirect limit'
}

function Save-Download($Artifact, [string]$Destination) {
    for ($attempt = 0; $attempt -lt 3; $attempt++) {
        try {
            $reply = Open-Download ([uri]$Artifact.url)
            try {
                $stream = $reply.GetResponseStream()
                try { Copy-Verified $stream $Destination $Artifact 'download' }
                finally { $stream.Dispose() }
            } finally { $reply.Close() }
            return
        } catch [Net.WebException], [IO.IOException] {
            [IO.File]::Delete($Destination)
            if ($attempt -eq 2) { throw 'DECKAWAY:The Windows download failed after three attempts. Check disk space and networking' }
            Start-Sleep -Seconds (1 + $attempt)
        }
    }
}

function Safe-ZipPath([string]$Name) {
    $parts = $Name.TrimEnd('/', '\') -split '[\\/]'
    if (-not $Name -or $Name.Length -gt 512 -or $parts.Count -gt 12) {
        throw 'DECKAWAY:The Windows ZIP contains an unsafe path'
    }
    foreach ($part in $parts) {
        if (-not $part -or $part -in '.', '..' -or $part -match '[\x00-\x1f:<>"/\\|?*]' -or
                $part -match '[ .]$' -or $part -match '^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9\u00b9\u00b2\u00b3]|LPT[1-9\u00b9\u00b2\u00b3]) *(\.|$)') {
            throw 'DECKAWAY:The Windows ZIP contains an unsafe path'
        }
    }
    return $parts -join '\'
}

function Expand-PinnedZip([string[]]$Archives, [string]$Destination) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $null = [IO.Directory]::CreateDirectory($Destination)
    $expanded = 0L
    $count = 0
    foreach ($archive in $Archives) {
        $zip = [IO.Compression.ZipFile]::OpenRead($archive)
        try {
            foreach ($entry in $zip.Entries) {
                $count++
                $expanded += $entry.Length
                $attributes = $entry.ExternalAttributes
                $kind = ($attributes -shr 16) -band 0xf000
                $directory = $entry.FullName.EndsWith('/') -or $entry.FullName.EndsWith('\')
                if ($count -gt 10000 -or $expanded -gt 12GB -or ($attributes -band 0x440) -or
                        ($directory -and ($kind -notin 0, 0x4000 -or $entry.Length -ne 0)) -or
                        (-not $directory -and $kind -notin 0, 0x8000)) {
                    throw 'DECKAWAY:The Windows ZIP contains a link, special file, or oversized extraction'
                }
                $target = Join-Path $Destination (Safe-ZipPath $entry.FullName)
                if ($directory) { $null = [IO.Directory]::CreateDirectory($target); continue }
                if ([IO.File]::Exists($target) -or [IO.Directory]::Exists($target)) {
                    throw 'DECKAWAY:The Windows ZIP contains a duplicate file'
                }
                $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
                $source = $entry.Open()
                try {
                    $output = [IO.File]::Open($target, 'CreateNew', 'Write', 'None')
                    try {
                        $buffer = New-Object byte[] (1024 * 1024)
                        $copied = 0L
                        while (($length = $source.Read($buffer, 0, $buffer.Length)) -gt 0) {
                            $copied += $length
                            if ($copied -gt $entry.Length) { throw 'DECKAWAY:The Windows ZIP entry exceeds its size' }
                            $output.Write($buffer, 0, $length)
                        }
                        if ($copied -ne $entry.Length) { throw 'DECKAWAY:The Windows ZIP entry was truncated' }
                        $output.Flush($true)
                    } finally { $output.Dispose() }
                } finally { $source.Dispose() }
            }
        } finally { $zip.Dispose() }
    }
}

function Quote-WinArgument([string]$Word) {
    # CommandLineToArgvW treats backslashes as escapes only before a quote.
    $escaped = [regex]::Replace($Word, '(\\*)"', '$1$1\"')
    return '"' + [regex]::Replace($escaped, '(\\+)$', '$1$1') + '"'
}

function Start-Native([string]$Exe, [string[]]$Arguments, [string]$Folder, [string]$Gpu, [hashtable]$Extra = @{}) {
    $system = [Environment]::SystemDirectory
    $libraries = @(Get-ChildItem -LiteralPath (Join-Path $Folder 'runtime') -Filter '*.dll' -File -Recurse |
                   Select-Object -ExpandProperty DirectoryName -Unique)
    $argumentsLine = ($Arguments | ForEach-Object { Quote-WinArgument $_ }) -join ' '
    $allowed = 'SystemRoot', 'windir', 'SystemDrive', 'TEMP', 'TMP', 'USERNAME', 'USERDOMAIN', 'USERPROFILE',
               'LOCALAPPDATA', 'APPDATA', 'ComSpec', 'PATHEXT', 'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE',
               'ProgramData', 'ProgramFiles', 'ProgramFiles(x86)', 'CommonProgramFiles', 'PSModulePath'
    $environment = @(Get-ChildItem Env: | Where-Object { $_.Name -notin $allowed })
    try {
        foreach ($item in $environment) { [Environment]::SetEnvironmentVariable($item.Name, $null, 'Process') }
        $env:Path = (@([IO.Path]::GetDirectoryName($Exe)) + $libraries + @($system, $env:SystemRoot)) -join ';'
        $env:CUDA_VISIBLE_DEVICES = $Gpu
        foreach ($name in $Extra.Keys) { [Environment]::SetEnvironmentVariable($name, $Extra[$name], 'Process') }
        # Local Windows Start-Process starts a separate hidden console. It can outlive the interop call.
        return Start-Process -FilePath $Exe -ArgumentList $argumentsLine -WorkingDirectory $Folder -WindowStyle Hidden -PassThru
    } finally {
        $env:Path = $env:CUDA_VISIBLE_DEVICES = $null
        foreach ($name in $Extra.Keys) { [Environment]::SetEnvironmentVariable($name, $null, 'Process') }
        foreach ($item in $environment) { [Environment]::SetEnvironmentVariable($item.Name, $item.Value, 'Process') }
    }
}

function Windows-Port([int[]]$Reserved = @(), [int]$Port = 0) {
    for ($attempt = 0; $attempt -lt 40; $attempt++) {
        # Below the dynamic range (49152+): WSL's mirrored networking reserves a random block of it at each boot.
        $candidate = if ($Port) { $Port } else { Get-Random -Minimum 20000 -Maximum 49000 }
        $listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, $candidate)
        $listener.ExclusiveAddressUse = $true
        try {
            $listener.Start()
            if ($candidate -notin $Reserved) { return $candidate }
        } catch [Net.Sockets.SocketException] {
            if ($Port) { throw 'DECKAWAY:The Windows model loopback port is already in use' }
        } finally { $listener.Stop() }
    }
    throw 'DECKAWAY:Windows could not reserve a loopback port for the model'
}

function Usable-Port($Data, [string]$Folder) {
    # A saved port nobody listens on but Windows refuses was reserved after a reboot (WSL takes a random
    # block): the release moves to another port and the panel learns it from the answer.
    try { return Windows-Port -Port $Data.port }
    catch {
        $listening = @(Get-NetTCPConnection -State Listen -LocalPort $Data.port -ErrorAction SilentlyContinue)
        if ($listening.Count) { throw }
    }
    $path = Join-Path $Folder 'release.json'
    $manifest = Read-NativeJson $path
    $manifest.port = Windows-Port @($Data.reserved)
    Write-NativeText $path ($manifest | ConvertTo-Json -Compress)
    return $manifest.port
}

function Native-Exe([string]$Folder) {
    Assert-Ordinary $Folder
    $manifest = Read-NativeJson (Join-Path $Folder 'release.json')
    if (-not $manifest) { return }
    $exe = Join-Path $Folder (Safe-ZipPath $manifest.executable)
    Assert-Ordinary $exe
    if ([IO.File]::Exists($exe) -and [IO.Path]::GetFileName($exe) -ieq 'llama-server.exe') { return $exe }
}

function Owned-Process([string]$Folder, [string]$Exe) {
    if (-not $Exe) { return }
    $record = Read-NativeJson (Join-Path $Folder 'process.json')
    if ($record) {
        $process = Get-Process -Id $record.id -ErrorAction SilentlyContinue
        if ($process) {
            try {
                $null = $process.Handle
                if (-not $process.HasExited -and $process.Path -ieq $Exe -and
                        [string]$process.StartTime.ToUniversalTime().Ticks -eq $record.started) { return $process }
            } catch [InvalidOperationException], [ComponentModel.Win32Exception] {}
        }
    }
    # If PowerShell or the panel stopped between launching and journaling, the executable and
    # private key-file argument together identify the release. A stale PID is never enough.
    $keyArg = (Quote-WinArgument '--api-key-file') + ' ' + (Quote-WinArgument (Join-Path $Folder 'api-key'))
    $candidates = @(Get-Process -Name 'llama-server' -ErrorAction SilentlyContinue | Where-Object { $_.Path -ieq $Exe })
    foreach ($process in $candidates) {
        try {
            $null = $process.Handle
            $processInfo = Get-CimInstance Win32_Process -Filter ("ProcessId = " + $process.Id)
            if (-not $process.HasExited -and $process.Path -ieq $Exe -and $processInfo.CommandLine -and
                    $processInfo.CommandLine.Contains($keyArg)) { return $process }
        } catch [InvalidOperationException], [ComponentModel.Win32Exception] {}
    }
}

function Owns-WindowsListener($Process, [int]$Port) {
    if (-not $Process -or $Process.HasExited) { return $false }
    $entries = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
                 Where-Object { $_.LocalAddress -in '127.0.0.1', '0.0.0.0', '::', '::ffff:127.0.0.1' })
    return $entries.Count -eq 1 -and $entries[0].LocalAddress -eq '127.0.0.1' -and
           [int]$entries[0].OwningProcess -eq $Process.Id -and -not $Process.HasExited
}

function Stop-OwnedProcess($Process) {
    if (-not $Process -or $Process.HasExited) { return }
    # Capture and hold the verified process handle before killing. Never kill a fresh lookup by PID.
    $null = $Process.Handle
    if (-not $Process.HasExited) {
        $Process.Kill()
        if (-not $Process.WaitForExit(10000)) { throw 'DECKAWAY:The Windows model process did not stop' }
    }
}

function Native-Request([int]$Port, [string]$Path, [string]$Key, $Body = $null) {
    $request = [Net.HttpWebRequest]::CreateHttp("http://127.0.0.1:$Port$Path")
    $request.Proxy = $null
    $request.AllowAutoRedirect = $false
    $request.Timeout = $request.ReadWriteTimeout = 120000
    $request.Accept = 'application/json'
    $request.Headers['Authorization'] = 'Bearer ' + $Key
    $request.Headers['x-api-key'] = $Key
    $request.Headers['anthropic-version'] = '2023-06-01'
    if ($null -ne $Body) {
        $request.Method = 'POST'
        $request.ContentType = 'application/json'
        $bytes = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 12 -Compress))
        $request.ContentLength = $bytes.Length
        $stream = $request.GetRequestStream()
        try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
    } else { $request.Timeout = $request.ReadWriteTimeout = 4000 }
    $reply = $request.GetResponse()
    try {
        if ([int]$reply.StatusCode -ne 200) { throw 'DECKAWAY:The Windows model returned an unexpected HTTP response' }
        $reader = $reply.GetResponseStream()
        $output = New-Object IO.MemoryStream
        try {
            $buffer = New-Object byte[] 16384
            while (($count = $reader.Read($buffer, 0, $buffer.Length)) -gt 0) {
                if ($output.Length + $count -gt 1MB) { throw 'DECKAWAY:The Windows model response was too large' }
                $output.Write($buffer, 0, $count)
            }
            return [Text.Encoding]::UTF8.GetString($output.ToArray()) | ConvertFrom-Json
        } finally { $reader.Dispose(); $output.Dispose() }
    } finally { $reply.Close() }
}

function Test-NativeModel($Process, [int]$Port, [string]$Key, [string]$Alias, [bool]$Smoke, [bool]$NoThinking = $false) {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $listed = $null
    while ($timer.Elapsed.TotalMinutes -lt 8) {
        if ($Process.HasExited) { throw 'DECKAWAY:The Windows model exited while loading. Check GPU memory and the NVIDIA driver' }
        if (Owns-WindowsListener $Process $Port) {
            try {
                $listed = Native-Request $Port '/v1/models' $Key
                break
            } catch [Net.WebException] {
                if ($_.Exception.Response) {
                    $status = [int]$_.Exception.Response.StatusCode
                    $_.Exception.Response.Close()
                    if ($status -ne 503) { throw "DECKAWAY:The Windows model endpoint returned HTTP $status" }
                }
            }
        }
        Start-Sleep -Milliseconds 1000
    }
    if (-not $listed) { throw 'DECKAWAY:The Windows model did not start within eight minutes' }
    if (-not ($listed.data | Where-Object { $_.id -ceq $Alias })) {
        throw 'DECKAWAY:The Windows endpoint did not list the expected model alias'
    }
    if (-not $Smoke) { return }
    $body = @{model=$Alias; max_tokens=256; temperature=0; extra_params=@{reasoning_effort='none'}
              messages=@(@{role='user';content='Reply with the word ready.'})}
    # Strata's Flash-Next thinks first unless told not to; 256 tokens would go to thinking.
    if ($NoThinking) { $body.thinking = @{type='disabled'} }
    if (-not (Owns-WindowsListener $Process $Port)) { throw 'DECKAWAY:The Windows model no longer owns its endpoint' }
    $reply = Native-Request $Port '/v1/messages' $Key $body
    if ($reply.type -cne 'message' -or $reply.role -cne 'assistant' -or $reply.model -cne $Alias -or
            -not ($reply.content | Where-Object { $_.type -ceq 'text' -and $_.text -is [string] -and $_.text.Trim() })) {
        throw 'DECKAWAY:The Windows model did not answer the Anthropic message test'
    }
    $body.messages[0].content = 'Call deck_healthcheck with ok=true.'
    $body.tools = @(@{name='deck_healthcheck';description='Report whether the connection works';
                     input_schema=@{type='object';properties=@{ok=@{type='boolean'}};required=@('ok')}})
    $body.tool_choice = @{type='tool';name='deck_healthcheck'}
    if (-not (Owns-WindowsListener $Process $Port)) { throw 'DECKAWAY:The Windows model no longer owns its endpoint' }
    $reply = Native-Request $Port '/v1/messages' $Key $body
    if ($reply.type -cne 'message' -or $reply.role -cne 'assistant' -or $reply.model -cne $Alias -or $reply.stop_reason -cne 'tool_use' -or
            -not ($reply.content | Where-Object { $_.type -ceq 'tool_use' -and $_.name -ceq 'deck_healthcheck' -and
                   $_.id -is [string] -and $_.id -and $_.input.ok -is [bool] -and $_.input.ok })) {
        throw 'DECKAWAY:The Windows model did not produce the expected Anthropic tool call'
    }
}

function Stage-WindowsModel($Data, [string]$Folder, [string]$Stage) {
    New-PrivateFolder $Stage
    $script:ProgressPath = Join-Path $Stage 'progress.json'
    try {
        $needed = [long]$Data.recipe.model.size
        foreach ($part in $Data.recipe.runtime.artifacts) { $needed += 3 * [long]$part.size }
        if ((New-Object IO.DriveInfo([IO.Path]::GetPathRoot($Stage))).AvailableFreeSpace -lt $needed) {
            throw 'DECKAWAY:The Windows inference volume does not have enough free space'
        }
        $archives = @()
        foreach ($part in $Data.recipe.runtime.artifacts) {
            $path = Join-Path $Stage ('runtime-' + $archives.Count + '.zip')
            Save-Download $part $path
            $archives += $path
        }
        Write-NativeProgress 'extract'
        Expand-PinnedZip $archives (Join-Path $Stage 'runtime')
        foreach ($archive in $archives) { [IO.File]::Delete($archive) }
        $executables = @(Get-ChildItem -LiteralPath (Join-Path $Stage 'runtime') -Filter 'llama-server.exe' -File -Recurse)
        if ($executables.Count -ne 1) { throw 'DECKAWAY:The Windows runtime requires exactly one llama-server.exe' }
        $exe = $executables[0].FullName
        Write-NativeProgress 'preflight'
        $preflight = Start-Native $exe @('--version') $Stage $Data.gpu
        if (-not $preflight.WaitForExit(15000)) {
            Stop-OwnedProcess $preflight
            throw 'DECKAWAY:The Windows llama-server version check timed out'
        }
        if ($preflight.ExitCode -ne 0) {
            throw 'DECKAWAY:The Windows runtime could not load. Update the NVIDIA driver and install the x64 Microsoft Visual C++ Redistributable'
        }
        $model = Join-Path $Stage 'model.gguf'
        if ($Data.candidate) {
            Assert-Ordinary $Data.candidate
            $source = [IO.File]::Open($Data.candidate, 'Open', 'Read', 'Read')
            try { Copy-Verified $source $model $Data.recipe.model 'verify' }
            finally { $source.Dispose() }
        } else { Save-Download $Data.recipe.model $model }
        $port = Windows-Port $Data.reserved
        $manifest = @{executable=$exe.Substring($Stage.Length + 1);port=$port}
        Write-NativeText (Join-Path $Stage 'release.json') ($manifest | ConvertTo-Json -Compress)
        Write-NativeText (Join-Path $Stage 'api-key') ([string]$Data.key + [Environment]::NewLine)
        [IO.Directory]::Move($Stage, $Folder)
        return @{port=$port}
    } catch {
        if ([IO.Directory]::Exists($Stage)) { Remove-Item -LiteralPath $Stage -Force -Recurse }
        throw
    }
}

function Run-WindowsOperation($Data) {
    if ($Data.id -cnotmatch '^[a-f0-9]{24}$') { throw 'DECKAWAY:Invalid Windows managed release ID' }
    if ($Data.action -in 'can-remove', 'purge') {
        $releases = Windows-Releases -ExistingOnly
        return Remove-NativeRelease $Data $releases (Join-Path $releases $Data.id)
    }
    $releases = Windows-Releases
    $folder = Join-Path $releases $Data.id
    $stage = Join-Path $releases ('.stage-' + $Data.id)
    Assert-Ordinary $folder
    Assert-Ordinary $stage
    if ($Data.action -eq 'stage') {
        if ($Data.recipe.engine -eq 'strata') { return Stage-StrataModel $Data $folder $stage }
        if ($Data.recipe.engine -eq 'basalt') { return Stage-BasaltModel $Data $folder $stage }
        if ($Data.recipe.engine -eq 'seppia') { return Stage-SeppiaModel $Data $folder $stage }
        return Stage-WindowsModel $Data $folder $stage
    }
    if ($Data.action -eq 'progress') {
        $progress = Read-NativeJson (Join-Path $stage 'progress.json')
        if ($progress) { return $progress }
        return @{phase='download';done=0;total=0}
    }
    $engine = Release-Engine $folder
    if ($engine -eq 'strata') { return Run-StrataOperation $Data $folder $stage }
    if ($engine -eq 'basalt') { return Run-BasaltOperation $Data $folder $stage }
    if ($engine -eq 'seppia') { return Run-SeppiaOperation $Data $folder $stage }
    $exe = Native-Exe $folder
    $process = Owned-Process $folder $exe
    if ($Data.action -eq 'inspect') { return @{running=(Owns-WindowsListener $process $Data.port);owned=[bool]$process} }
    if ($Data.action -in 'stop', 'cleanup') {
        Stop-OwnedProcess $process
        if ($Data.action -eq 'cleanup') {
            foreach ($path in @($stage, $folder)) {
                if ([IO.Directory]::Exists($path)) { Remove-Item -LiteralPath $path -Force -Recurse }
            }
        }
        return @{running=$false}
    }
    if ($Data.action -ne 'start' -or -not $exe) { throw 'DECKAWAY:The staged Windows model runtime is missing' }
    $manifest = Read-NativeJson (Join-Path $folder 'release.json')
    if ($manifest.port -ne $Data.port) { throw 'DECKAWAY:The saved Windows model port changed' }
    $keyPath = Join-Path $folder 'api-key'
    Assert-Ordinary $keyPath
    $key = [IO.File]::ReadAllText($keyPath).Trim()
    if ($key -cnotmatch '^[a-f0-9]{64}$') { throw 'DECKAWAY:The Windows model key file is invalid' }
    if (-not $process) {
        $Data.port = Usable-Port $Data $folder
        $arguments = @('--host', '127.0.0.1', '--port', [string]$Data.port, '--model', (Join-Path $folder 'model.gguf'),
                       '--alias', $Data.model, '--api-key-file', $keyPath) + @($Data.args)
        $process = Start-Native $exe $arguments $folder $Data.gpu
        try {
            $identity = @{id=$process.Id;started=[string]$process.StartTime.ToUniversalTime().Ticks}
            Write-NativeText (Join-Path $folder 'process.json') ($identity | ConvertTo-Json -Compress)
        } catch { Stop-OwnedProcess $process; throw }
    }
    Test-NativeModel $process $Data.port $key $Data.model $Data.smoke
    return @{running=$true;key=$key;port=$Data.port}
}

__STRATA__
if ($DeckAwayPayload) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    if ($DeckAwayPayload.action -eq 'control') {
        New-PrivateFolder ([IO.Path]::GetFullPath($DeckAwayPayload.directory))
        @{ready=$true}
    } elseif ($DeckAwayPayload.action -eq 'worker-locator') {
        Write-WorkerLocator $DeckAwayPayload
    } elseif ($DeckAwayPayload.action -in 'inspect', 'progress') { Run-WindowsOperation $DeckAwayPayload }
    else {
        if ($DeckAwayPayload.id -cnotmatch '^[a-f0-9]{24}$') { throw 'DECKAWAY:Invalid Windows managed release ID' }
        $mutex = New-Object Threading.Mutex($false, ('Local\DeckAwayInference.' + $DeckAwayPayload.id))
        $acquired = $false
        try {
            try { $acquired = $mutex.WaitOne(10000) }
            catch [Threading.AbandonedMutexException] { $acquired = $true }
            if (-not $acquired) { throw 'DECKAWAY:A Windows command is still working on this release. Wait for it to finish and retry' }
            Run-WindowsOperation $DeckAwayPayload
        } finally {
            if ($acquired) { $mutex.ReleaseMutex() }
            $mutex.Dispose()
        }
    }
}
"""


_SCRIPT = _SCRIPT.replace('__STRATA__', STRATA_SCRIPT + BASALT_SCRIPT + SEPPIA_SCRIPT, 1)


class WindowsLocalInference(LocalInference):
    def __init__(self, directory, register, in_use, switch_lock=None, windows=None, **options):
        self.windows = windows if windows is not None else Windows()
        self._health = {}
        self._checking = set()
        self._state_prepared = False
        super().__init__(directory, register, in_use, switch_lock, **options)

    @staticmethod
    def _valid_state(state):
        if not isinstance(state, dict) or state.keys() != {'active', 'previous', 'wanted', 'releases'}:
            return False
        releases = state['releases']
        if not isinstance(state['wanted'], bool) or not isinstance(releases, dict):
            return False
        fields = ('id', 'name', 'recipe_id', 'profile_id', 'model', 'gpu_id', 'url')
        for identifier, release in releases.items():
            if (not RELEASE_ID.fullmatch(identifier) or not isinstance(release, dict)
                    or any(not isinstance(release.get(field), str) for field in fields) or release['id'] != identifier
                    or not valid_retirement(release)):
                return False
            port = release.get('port')
            if type(port) is not int or not 0 <= port <= 65535:
                return False
            if port == 0:
                if release['url'] or release['profile_id']:
                    return False
            elif release['url'] != f'http://{LOOPBACK}:{port}':
                return False
        return all(identifier is None or (isinstance(identifier, str) and identifier in releases
                                         and releases[identifier]['profile_id'])
                   for identifier in (state['active'], state['previous']))

    def _recipe(self, identity):
        return get_recipe(identity, 'windows')

    def scan(self, roots=()):
        return inventory(roots=roots, windows=self.windows)

    def _native(self, action, release, timeout=18, **payload):
        return invoke(_SCRIPT, {'action': action, 'id': release['id'], 'port': release['port'], **payload},
                      timeout=timeout, windows=self.windows)

    def _prepare_control_state(self):
        if native_windows():
            result = invoke(_SCRIPT, {'action': 'control', 'directory': str(self.directory)}, windows=self.windows)
            if result.get('ready') is not True:
                raise InferenceError('The Windows model control directory could not be secured')
        else:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            if self.directory.is_symlink() or self.directory.stat().st_mode & 0o077:
                raise InferenceError('The Windows model control directory must be private and must not be a symlink')

    def _save(self, **changes):
        if not self._state_prepared:
            self._prepare_control_state()
            self._state_prepared = True
        super()._save(**changes)

    def _available(self, release):
        if self.transition or not self.state['wanted'] or not release['port']:
            return False
        identifier = release['id']
        measured, healthy = self._health.get(identifier, (0, False))
        if time.monotonic() - measured > 2 and identifier not in self._checking:
            self._checking.add(identifier)
            threading.Thread(target=self._refresh, args=(release,), name='deckaway-windows-model-health',
                             daemon=True).start()
        return healthy and unshadowed(release['port'])

    def _check(self, release):
        try:
            return unshadowed(release['port']) and self._native('inspect', release)['running'] is True \
                and unshadowed(release['port'])
        except (OSError, ValueError, KeyError):
            return False

    def _refresh(self, release):
        healthy = self._check(release)
        with self.lock:
            self._health[release['id']] = time.monotonic(), healthy
            self._checking.discard(release['id'])

    def available(self, profile_id, *, managed=False):
        with self.lock:
            release = next((item for item in self.state['releases'].values()
                            if item['profile_id'] == profile_id), None)
            if not release:
                return not managed
            if self.transition or not self.state['wanted'] or release['id'] != self.state['active']:
                return False
        healthy = self._check(release)
        with self.lock:
            self._health[release['id']] = time.monotonic(), healthy
            return healthy and not self.transition and self.state['wanted'] and release['id'] == self.state['active']

    def _select(self, recipe, gpu_id, candidate_id, roots):
        scanned = self.scan(roots)
        if not scanned['supported']:
            raise InferenceError('Managed Windows models require Windows x64 and a supported NVIDIA GPU with 24 GB of memory')
        cards = [card for card in scanned['gpus'] if card['eligible'] and card['total_mib'] >= recipe['min_vram_mib']
                 and (not gpu_id or card['id'] == gpu_id)]
        if not cards:
            raise InferenceError('Select an eligible Windows NVIDIA GPU with 24 GB of memory')
        gpu = max(cards, key=lambda card: card['free_mib'])
        candidate = next((item for item in scanned['candidates'] if item['id'] == candidate_id), None)
        if candidate_id and not candidate:
            raise InferenceError('The Windows cached model changed or disappeared. Scan again to select it')
        return gpu, candidate, scanned['candidates']

    def _poll_stage(self, release, finished):
        while not finished.wait(2):
            try:
                progress = self._native('progress', release, timeout=8)
                if not finished.is_set():
                    self._progress(progress['phase'], progress['done'], progress['total'])
            except (OSError, ValueError, KeyError):
                pass

    def _install(self, recipe, gpu_id, candidate_id, roots):
        self._progress('inventory')
        with self.switch_lock:
            with self.lock:
                outgoing = self.state['releases'].get(self.state['active'])
            self._check_unused(outgoing)
        card, candidate, found = self._select(recipe, gpu_id, candidate_id, roots)
        gpu = card['id']
        if (card['free_mib'] < MIN_FREE_MIB and
                (not outgoing or outgoing['gpu_id'] != gpu or not self._native('inspect', outgoing).get('owned'))):
            raise InferenceError(GPU_BUSY)
        release = {'id': secrets.token_hex(12), 'profile_id': '', 'name': recipe['name'], 'recipe_id': recipe['id'],
                   'model': recipe['model']['alias'], 'gpu_id': gpu, 'port': 0, 'url': ''}
        with self.lock:
            reserved = [item['port'] for item in self.state['releases'].values() if item['port']]
            self._record(release)
        self._progress('download')
        finished = threading.Event()
        progress = threading.Thread(target=self._poll_stage, args=(release, finished),
                                    name='deckaway-windows-model-progress', daemon=True)
        progress.start()
        try:
            try:
                engine = recipe.get('engine')
                extra = {'strata': {'patcher': PATCHER, 'reuse': reusable(recipe, found)},
                         'basalt': {'gate': GATE, 'reuse': reusable(recipe, found)},
                         'seppia': {'reuse': reusable(recipe, found)}}.get(engine, {})
                staged = self._native('stage', release, timeout=12 * 3600 if engine == 'strata' else 8 * 3600,
                                      recipe=recipe, gpu=gpu, candidate=candidate['path'] if candidate else '',
                                      reserved=reserved, key=secrets.token_hex(32), **extra)
            finally:
                finished.set()
                progress.join()
            port = staged.get('port')
            if type(port) is not int or not 1 <= port <= 65535 or port in reserved:
                raise InferenceError('Windows did not reserve a valid model loopback port')
            if not unshadowed(port):
                raise InferenceError('The Windows model port is shadowed inside WSL. Close the WSL listener and retry')
            release = dict(release, port=port, url=f'http://{LOOPBACK}:{port}')
            with self.lock:
                self._record(release)
            self._switch(release)
        except Exception:
            self._discard(release)
            raise

    def _release_key(self, release, launched):
        return launched

    def _launch(self, release, smoke=False):
        self._progress('start')
        if not unshadowed(release['port']):
            raise InferenceError('The Windows model port is shadowed inside WSL. Close the WSL listener and retry')
        if not self._native('inspect', release).get('owned'):
            scanned = self.scan()
            gpu = next((card for card in scanned['gpus'] if card['id'] == release['gpu_id'] and card['eligible']), None)
            if not gpu or gpu['free_mib'] < MIN_FREE_MIB:
                raise InferenceError(GPU_BUSY)
        recipe = self._recipe(release['recipe_id'])
        minutes = recipe.get('start_minutes', 12)
        with self.lock:
            taken = sorted({item['port'] for item in self.state['releases'].values()
                            if item['id'] != release['id'] and item['port']})
        started = self._native('start', release, timeout=(minutes + 10) * 60 + 30, model=release['model'],
                               args=recipe['args'], gpu=release['gpu_id'], smoke=smoke,
                               label=recipe['model'].get('label', ''), minutes=minutes, reserved=taken,
                               **({'basalt': recipe['basalt']} if recipe.get('engine') == 'basalt' else {}))
        key = started.get('key')
        if (started.get('running') is not True or not isinstance(key, str)
                or not re.fullmatch(r'[a-f0-9]{64}', key)):
            raise InferenceError('Windows did not prove ownership of the model endpoint')
        port = started.get('port', release['port'])
        if port != release['port']:
            self._move(release, port, taken, key, recipe)
        if not unshadowed(release['port']):
            raise InferenceError('The Windows model port is shadowed inside WSL. Close the WSL listener and retry')
        try:
            result = model_request(release['port'], '/v1/models', key)
        except (ValueError, OSError) as error:
            if native_windows():
                raise InferenceError('The panel could not reach the Windows model on loopback') from error
            raise InferenceError('WSL could not reach the Windows model on loopback. Rerun the DeckAway Windows installer to restore mirrored networking') from error
        if not has_model(result, release['model']):
            raise InferenceError('The panel loopback endpoint did not list the expected Windows model alias')
        with self.lock:
            self._health[release['id']] = time.monotonic(), True
        return key

    def _move(self, release, port, taken, key, recipe):
        """Windows reserved the saved port after a reboot (WSL takes a random block); the model now serves on
        another one, so the release and its profile follow it."""
        if type(port) is not int or not 1 <= port <= 65535 or port in taken:
            raise InferenceError('Windows did not reserve a valid model loopback port')
        release.update(port=port, url=f'http://{LOOPBACK}:{port}')
        with self.switch_lock, self.lock:
            self._record(dict(release))
            if release['profile_id']:
                self.register(release['id'], release['name'], release['url'], release['model'], key,
                              recipe['parameters']['context'])

    def _stop_process(self, release):
        self._native('stop', release)
        with self.lock:
            self._health[release['id']] = time.monotonic(), False

    def _discard(self, release):
        self._native('cleanup', release)
        with self.lock:
            self._health.pop(release['id'], None)
            self._unrecord(release)

    def _remove_files(self, release, *, delete):
        result = self._native('purge' if delete else 'can-remove', release, timeout=60)
        if result.get('removed') is not True:
            raise InferenceError('The Windows managed release could not be removed')
        if delete:
            with self.lock:
                self._health.pop(release['id'], None)

    def _restore(self):
        with self.lock:
            active_id = self.state['active']
            wanted = self.state['wanted']
            releases = list(self.state['releases'].values())
        for release in releases:
            if 'retired_profile_id' in release:
                continue
            if release['id'] != active_id:
                if release['profile_id']:
                    self._stop_process(release)
                else:
                    self._discard(release)
        if active := self.state['releases'].get(active_id):
            if wanted:
                self._start(active)
            else:
                self._stop_process(active)
        self._resume_removals(releases)
