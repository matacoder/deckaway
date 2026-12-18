"""Read-only model discovery in the native Windows user's PowerShell process."""

import re
import subprocess
from pathlib import PureWindowsPath

from .model_inventory import MAX_CUSTOM_ROOTS, parse_gpus

_WINDOWS_PATH = re.compile(r'^[A-Za-z]:[\\/][^:\x00-\x1f]+$')
_CANDIDATE_ID = re.compile(r'^[0-9a-f]{64}$')
_MODEL_ALIAS = re.compile(r'^[a-z0-9_./:-]{1,200}$', re.IGNORECASE | re.ASCII)
_SERVERS = {f'http://127.0.0.1:{port}' for port in (8090, 1234, 8888)}

# Keep the script in the release package and use ASCII syntax supported by PowerShell 5.1.
WINDOWS_INVENTORY_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$privateNames = @('.aws','.claude','.codex','.config','.git','.gnupg','.ssh','cc-panel','System Volume Information','$Recycle.Bin',
                  'venv','node_modules','site-packages','__pycache__')  # the last ones: thousands of files, never models

function Get-ModelPath([string]$Value) {
    if ($Value -notmatch '^[a-z]:[\\/]' -or $Value.Substring(2) -match '[:\x00-\x1f]') { return }
    try {
        $full = [IO.Path]::GetFullPath($Value).TrimEnd('\')
        if ($full.Length -gt 2) { return $full }
    } catch { }
}

function Test-PathPrefix([string]$Path, [string]$Parent) {
    return $Path -eq $Parent -or $Path.StartsWith($Parent + '\', [StringComparison]::OrdinalIgnoreCase)
}

function Test-PlainPath([string]$Path, [bool]$Directory) {
    try {
        $attrs = [IO.File]::GetAttributes($Path)
        if (($attrs -band [IO.FileAttributes]::ReparsePoint) -or
            [bool]($attrs -band [IO.FileAttributes]::Directory) -ne $Directory) { return $false }
        $parent = [IO.Path]::GetDirectoryName($Path)
        while ($parent -and $parent.Length -gt 3) {
            if ([IO.File]::GetAttributes($parent) -band [IO.FileAttributes]::ReparsePoint) { return $false }
            $parent = [IO.Path]::GetDirectoryName($parent)
        }
        return $true
    } catch { return $false }
}

function Test-ModelRoot([string]$Path) {
    foreach ($protected in @($profileRoot,$localData,$roamingData)) {
        if ($protected -and (Test-PathPrefix $protected $Path)) { return $false }
    }
    foreach ($protected in @($windowsRoot,$managedLocal,$managedRoaming)) {
        if ($protected -and (Test-PathPrefix $Path $protected)) { return $false }
    }
    foreach ($part in $Path.Substring(3).Split('\')) {
        if ($privateNames -contains $part) { return $false }
    }
    try {
        $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($Path))
        return $drive.DriveType -in @('Fixed','Removable') -and (Test-PlainPath $Path $true)
    } catch { return $false }
}

function Read-Prefix($Stream, [int]$Limit) {
    $bytes = [byte[]]::new($Limit)
    $count = 0
    while ($count -lt $Limit) {
        $more = $Stream.Read($bytes, $count, $Limit - $count)
        if ($more -eq 0) { break }
        $count += $more
    }
    return @{bytes=$bytes; count=$count}
}

function Read-Manifest([string]$Path) {
    if (!(Test-PlainPath $Path $false)) { return }
    try {
        $stream = [IO.File]::Open($Path, 'Open', 'Read', 'ReadWrite, Delete')
        try {
            if ($stream.Length -gt 32768) { return }
            $prefix = Read-Prefix $stream 32769
            if ($prefix.count -le 32768) {
                $text = [Text.Encoding]::UTF8.GetString($prefix.bytes, 0, $prefix.count)
                return ConvertFrom-Json -InputObject $text
            }
        } finally { $stream.Dispose() }
    } catch { }
}

function Get-HubBlob([string]$Path, [string]$Root) {
    $parts = $Path.Substring($Root.Length + 1).Split('\')
    if ($parts.Count -lt 4 -or $parts[0] -notlike 'models--*' -or $parts[1] -ne 'snapshots') { return }
    $ownBlobs = [IO.Path]::Combine($Root, $parts[0], 'blobs')
    $sharedBlobs = [IO.Path]::Combine($Root, 'blobs')
    for ($hop = 0; $hop -lt 3; $hop++) {
        if (Test-PlainPath $Path $false) { return $Path }
        try {
            $parent = [IO.Path]::GetDirectoryName($Path)
            if (!(Test-PlainPath $parent $true)) { return }
            $entry = Get-Item -LiteralPath $Path -Force
            $targets = @($entry.Target)
            if ($entry.LinkType -ne 'SymbolicLink' -or $targets.Count -ne 1 -or !$targets[0]) { return }
            $target = [string]$targets[0]
            if (![IO.Path]::IsPathRooted($target)) { $target = [IO.Path]::Combine($parent, $target) }
            $Path = Get-ModelPath $target
            if (!$Path -or [IO.Path]::GetFileName($Path).StartsWith('.')) { return }
            $parent = [IO.Path]::GetDirectoryName($Path)
            if ($parent -ne $ownBlobs -and [IO.Path]::GetDirectoryName($parent) -ne $sharedBlobs) { return }
        } catch { return }
    }
}

function Get-ModelCandidate([string]$Path, [string]$Name, [string]$Source) {
    if ($seenFiles.Contains($Path) -or !(Test-PlainPath $Path $false)) { return }
    try {
        $stream = [IO.File]::Open($Path, 'Open', 'Read', 'ReadWrite, Delete')
        try {
            $prefix = Read-Prefix $stream 8
            $magic = [Text.Encoding]::ASCII.GetString($prefix.bytes, 0, $prefix.count)
            # A Basalt model pack starts with BASALTMF.
            if (!$magic.StartsWith('GGUF') -and !($Name.EndsWith('.basalt', [StringComparison]::OrdinalIgnoreCase) -and $magic -eq 'BASALTMF')) { return }
            $length = $stream.Length
        } finally { $stream.Dispose() }
        $metadata = [IO.FileInfo]::new($Path)
        $identity = '{0}|{1}|{2}|{3}' -f $Path.ToUpperInvariant(),$length,$metadata.LastWriteTimeUtc.Ticks,$metadata.CreationTimeUtc.Ticks
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $hash = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($identity)) }
        finally { $sha.Dispose() }
        $null = $seenFiles.Add($Path)
        return @{
            id=[BitConverter]::ToString($hash).Replace('-','').ToLowerInvariant()
            path=$Path; name=$Name; size=$length; source=$Source
        }
    } catch { }
}

function Find-RootModels([string]$Root, [string]$Source) {
    $start = $Root
    if ($Source -eq 'ollama') { $start = [IO.Path]::Combine($Root, 'manifests') }
    $pending = [Collections.Generic.Queue[object]]::new()
    $pending.Enqueue(@{path=$start; depth=0})
    $remaining = 4096
    while ($pending.Count) {
        $current = $pending.Dequeue()
        if (!(Test-PlainPath $current.path $true)) { continue }
        try {
            $iterator = [IO.Directory]::EnumerateFileSystemEntries($current.path).GetEnumerator()
            try {
                while ($iterator.MoveNext()) {
                    if ($remaining -le 0) { $scan.truncated = $true; return }
                    $remaining--
                    $path = $iterator.Current
                    $name = [IO.Path]::GetFileName($path)
                    if ($name.StartsWith('.') -or $privateNames -contains $name) { continue }
                    try { $attrs = [IO.File]::GetAttributes($path) } catch { continue }
                    if ($attrs -band [IO.FileAttributes]::Directory) {
                        if ($attrs -band [IO.FileAttributes]::ReparsePoint) { continue }
                        if ($Source -eq 'huggingface' -and (
                            ($current.depth -eq 0 -and $name -notlike 'models--*') -or
                            ($current.depth -eq 1 -and $name -ne 'snapshots')
                        )) { continue }
                        if ($current.depth -ge 8) { $scan.truncated = $true }
                        else { $pending.Enqueue(@{path=$path; depth=$current.depth + 1}) }
                        continue
                    }
                    $candidate = $null
                    if ($Source -eq 'ollama') {
                        $manifest = Read-Manifest $path
                        foreach ($layer in $manifest.layers) {
                            if ($layer.mediaType -ne 'application/vnd.ollama.image.model' -or
                                $layer.digest -cnotmatch '^sha256:[0-9a-f]{64}$') { continue }
                            $blob = [IO.Path]::Combine($Root, 'blobs', $layer.digest.Replace(':','-'))
                            $tag = [IO.Path]::GetFileName($current.path) + ':' + $name
                            $candidate = Get-ModelCandidate $blob $tag $Source
                            if ($candidate) { break }
                        }
                    } elseif ($name.EndsWith('.gguf', [StringComparison]::OrdinalIgnoreCase) -or
                              $name.EndsWith('.basalt', [StringComparison]::OrdinalIgnoreCase)) {
                        $target = $path
                        if ($Source -eq 'huggingface') { $target = Get-HubBlob $path $Root }
                        if ($target) { $candidate = Get-ModelCandidate $target $name $Source }
                    }
                    if ($candidate) {
                        if ($foundModels.Count -ge 256) { $scan.truncated = $true; return }
                        $foundModels.Add($candidate)
                    }
                }
            } finally { $iterator.Dispose() }
        } catch { }
    }
}

function Get-NvidiaReport {
    $binary = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
    if (![IO.File]::Exists($binary)) {
        $binary = Join-Path $env:ProgramFiles 'NVIDIA Corporation\NVSMI\nvidia-smi.exe'
    }
    if (![IO.File]::Exists($binary)) {
        $command = Get-Command -Name 'nvidia-smi.exe' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (!$command) { return }
        $binary = $command.Source
    }
    $process = [Diagnostics.Process]::new()
    try {
        $process.StartInfo.FileName = $binary
        $process.StartInfo.Arguments = '--query-gpu=index,uuid,name,memory.total,memory.free --format=csv,noheader,nounits'
        $process.StartInfo.UseShellExecute = $false
        $process.StartInfo.CreateNoWindow = $true
        $process.StartInfo.RedirectStandardOutput = $true
        $process.StartInfo.RedirectStandardError = $true
        if (!$process.Start()) { return }
        $output = $process.StandardOutput.ReadToEndAsync()
        $null = $process.StandardError.ReadToEndAsync()
        if (!$process.WaitForExit(2500)) { $process.Kill(); return }
        if ($process.ExitCode -eq 0 -and $output.Wait(250)) { return $output.Result }
    } catch { }
    finally { $process.Dispose() }
}

function Find-LocalModelServers {
    foreach ($port in @(8090,1234,8888)) {
        $url = 'http://127.0.0.1:' + $port
        $request = [Net.HttpWebRequest]::Create($url + '/v1/models')
        $request.Proxy = $null
        $request.AllowAutoRedirect = $false
        $request.Timeout = 450
        $request.ReadWriteTimeout = 450
        try {
            $response = $request.GetResponse()
            try {
                if ([int]$response.StatusCode -ne 200 -or $response.ContentLength -gt 32768) { continue }
                $stream = $response.GetResponseStream()
                $clock = [Diagnostics.Stopwatch]::StartNew()
                $bytes = [byte[]]::new(32769)
                $count = 0
                while ($count -lt $bytes.Length -and $clock.ElapsedMilliseconds -lt 450) {
                    if ($stream.CanTimeout) { $stream.ReadTimeout = [Math]::Max(1, 450 - [int]$clock.ElapsedMilliseconds) }
                    $read = $stream.Read($bytes, $count, $bytes.Length - $count)
                    if (!$read) { break }
                    $count += $read
                }
                if ($count -gt 32768 -or $clock.ElapsedMilliseconds -ge 450) { continue }
                $listing = ConvertFrom-Json -InputObject ([Text.Encoding]::UTF8.GetString($bytes, 0, $count))
                if ($null -eq $listing.data) { continue }
                $aliases = @($listing.data | ForEach-Object { $_.id } |
                    Where-Object { $_ -is [string] -and $_ -match '^[a-z0-9_./:-]{1,200}$' } | Select-Object -First 32 -Unique)
                @{url=$url; models=$aliases; authentication_required=$false}
            } finally { $response.Dispose() }
        } catch [Net.WebException] {
            $response = $_.Exception.Response
            if ($response) {
                try {
                    if ([int]$response.StatusCode -in @(401,403)) {
                        @{url=$url; models=@(); authentication_required=$true}
                    }
                } finally { $response.Dispose() }
            }
        } catch { }
    }
}

$scan = @{reason=''; nvidia_smi=''; truncated=$false; free_disk_bytes=$null; existing_servers=@()}
$profileRoot = Get-ModelPath $env:USERPROFILE
$localData = Get-ModelPath $env:LOCALAPPDATA
$roamingData = Get-ModelPath $env:APPDATA
$windowsRoot = Get-ModelPath $env:SystemRoot
$managedLocal = if ($localData) { [IO.Path]::Combine($localData,'DeckAway') }
$managedRoaming = if ($roamingData) { [IO.Path]::Combine($roamingData,'DeckAway') }
$seenRoots = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
$seenFiles = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
$foundRoots = [Collections.Generic.List[string]]::new()
$foundModels = [Collections.Generic.List[object]]::new()
$roots = [Collections.Generic.List[object]]::new()

if ($PSVersionTable.PSVersion -lt [version]'5.1') { $scan.reason = 'powershell_unsupported' }
else {
    $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    $version = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -ErrorAction SilentlyContinue
    if (![Environment]::Is64BitOperatingSystem -or $arch -ne 'AMD64' -or
        !($version.CurrentBuildNumber -as [int]) -or [int]$version.CurrentBuildNumber -lt 22000 -or
        $version.InstallationType -ne 'Client') { $scan.reason = 'unsupported_platform' }
    else { $scan.nvidia_smi = Get-NvidiaReport }
}

if ($profileRoot) {
    $roots.Add(@{path=[IO.Path]::Combine($profileRoot,'.lmstudio','models'); source='lmstudio'})
    $roots.Add(@{path=[IO.Path]::Combine($profileRoot,'.cache','lm-studio','models'); source='lmstudio'})
}
if ($localData) {
    $roots.Add(@{path=[IO.Path]::Combine($localData,'LM Studio','models'); source='lmstudio'})
    $roots.Add(@{path=[IO.Path]::Combine($localData,'lm-studio','models'); source='lmstudio'})
    $roots.Add(@{path=[IO.Path]::Combine($localData,'huggingface','hub'); source='huggingface'})
    try {
        $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($localData))
        $scan.free_disk_bytes = $drive.AvailableFreeSpace
    } catch { }
}
$hfHub = $env:HF_HUB_CACHE
if (!$hfHub) { $hfHub = $env:HUGGINGFACE_HUB_CACHE }
if (!$hfHub -and $env:HF_HOME) { $hfHub = [IO.Path]::Combine($env:HF_HOME,'hub') }
if (!$hfHub -and $env:XDG_CACHE_HOME) { $hfHub = [IO.Path]::Combine($env:XDG_CACHE_HOME,'huggingface','hub') }
if (!$hfHub -and $profileRoot) { $hfHub = [IO.Path]::Combine($profileRoot,'.cache','huggingface','hub') }
if ($hfHub) { $roots.Add(@{path=$hfHub; source='huggingface'}) }
if ($env:OLLAMA_MODELS) { $roots.Add(@{path=$env:OLLAMA_MODELS; source='ollama'}) }
if ($profileRoot) {
    $roots.Add(@{path=[IO.Path]::Combine($profileRoot,'.ollama','models'); source='ollama'})
    $roots.Add(@{path=[IO.Path]::Combine($profileRoot,'models'); source='models'})
    # Where the Basalt recipe (3090-ai-recepts findings/basalt.md) keeps its model packs.
    $roots.Add(@{path=[IO.Path]::Combine($profileRoot,'basalt','models'); source='models'})
}
# A `models` folder at the top of any internal drive: that is where big files go when the system drive is full.
foreach ($drive in [IO.DriveInfo]::GetDrives()) {
    try { if ($drive.DriveType -eq 'Fixed' -and $drive.IsReady) { $roots.Add(@{path=[IO.Path]::Combine($drive.Name,'models'); source='models'}) } } catch { }
}
foreach ($root in @($DeckAwayPayload.roots) | Select-Object -First 8) {
    if ($root -is [string]) { $roots.Add(@{path=$root; source='custom'}) }
}
foreach ($root in $roots) {
    $path = Get-ModelPath $root.path
    if ($path -and !$seenRoots.Contains($path) -and (Test-ModelRoot $path)) {
        $null = $seenRoots.Add($path)
        $foundRoots.Add($path)
        Find-RootModels $path $root.source
    }
}
$scan.roots = $foundRoots.ToArray()
$scan.candidates = $foundModels.ToArray()
$scan.existing_servers = @(Find-LocalModelServers)
$scan
"""


def _windows_path(path):
    return isinstance(path, str) and len(path) <= 1024 and bool(_WINDOWS_PATH.fullmatch(path))


def _candidate(record):
    if not isinstance(record, dict):
        return False
    identity, path, name, size, source = (record.get(key) for key in ('id', 'path', 'name', 'size', 'source'))
    return (
        isinstance(identity, str) and bool(_CANDIDATE_ID.fullmatch(identity))
        and _windows_path(path) and str(PureWindowsPath(path)) == path and '..' not in PureWindowsPath(path).parts
        and isinstance(name, str) and bool(name)
        and type(size) is int and size >= 4
        and source in ('lmstudio', 'huggingface', 'ollama', 'models', 'custom')
    )


def _server(record):
    if not isinstance(record, dict):
        return False
    url = record.get('url')
    return isinstance(url, str) and url in _SERVERS and isinstance(record.get('models'), list) and (
        type(record.get('authentication_required')) is bool
    )


def inventory(roots=(), *, invoke=None, windows=None):
    if not isinstance(roots, (list, tuple)) or any(not _windows_path(path) for path in roots[:MAX_CUSTOM_ROOTS]):
        raise ValueError('Use absolute Windows model folders, such as D:\\models')
    report = {
        'platform': 'windows', 'supported': False, 'reason': 'windows_unavailable',
        'gpus': [], 'candidates': [], 'roots': [], 'truncated': len(roots) > MAX_CUSTOM_ROOTS,
        'free_disk_bytes': None, 'existing_servers': [],
    }
    try:
        if invoke is None:
            from .local_windows import invoke
        scanned = invoke(
            WINDOWS_INVENTORY_SCRIPT, {'roots': list(roots[:MAX_CUSTOM_ROOTS])}, timeout=20, windows=windows,
        )
    except (ImportError, OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return report
    if not isinstance(scanned, dict) or scanned.get('reason') not in ('', 'unsupported_platform', 'powershell_unsupported'):
        return report
    reason = scanned['reason']
    cards = parse_gpus(scanned['nvidia_smi']) if isinstance(scanned.get('nvidia_smi'), str) and not reason else []
    if not reason and not any(card['eligible'] for card in cards):
        reason = 'unsupported_gpu' if cards else 'nvidia_unavailable'
    if any(not isinstance(scanned.get(key, []), list) for key in ('candidates', 'roots', 'existing_servers')):
        return report
    free_disk = scanned.get('free_disk_bytes')
    servers = []
    for server in scanned.get('existing_servers', []):
        if _server(server):
            aliases = [
                alias for alias in server['models'][:32]
                if isinstance(alias, str) and _MODEL_ALIAS.fullmatch(alias)
            ]
            servers.append({'url': server['url'], 'models': aliases, 'authentication_required': server['authentication_required']})
    report.update(
        supported=not reason, reason=reason, gpus=cards,
        candidates=[item for item in scanned.get('candidates', []) if _candidate(item)],
        roots=[path for path in scanned.get('roots', []) if _windows_path(path)],
        truncated=report['truncated'] or scanned.get('truncated') is True,
        free_disk_bytes=free_disk if type(free_disk) is int and free_disk >= 0 else None,
        existing_servers=servers,
    )
    return report
