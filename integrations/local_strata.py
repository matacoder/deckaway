"""Windows PowerShell for recipes served by Strata instead of llama.cpp (`engine: strata`).

Strata's Terminal (pinned archive with its own Python) runs `strata launch` on the release's model folder. Every
program it starts, including the engine and draft model it fetches from its signed feed, lives under the release
folder (`STRATA_DATA_DIR`), so a process is ours exactly when its executable is there. The key reaches Strata
through an environment variable it is told the name of, never on a command line.
Appended to `local_windows._SCRIPT` before its dispatch; uses that script's helpers.
"""
from pathlib import Path

PATCHER = (Path(__file__).with_name("gguf_patch.py")).read_text(encoding="ascii")

SCRIPT = r"""
function Release-Engine([string]$Folder) {
    $manifest = Read-NativeJson (Join-Path $Folder 'release.json')
    if ($manifest -and $manifest.engine -in 'strata', 'basalt', 'seppia') { return [string]$manifest.engine }
    return 'llama'
}

function Release-Processes([string]$Folder) {
    $prefix = $Folder.TrimEnd('\') + '\'
    return @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $path = $null
        try { $path = $_.Path } catch {}
        $path -and $path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) })
}

function Release-Listener([string]$Folder, [int]$Port) {
    $entries = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
    if ($entries.Count -ne 1 -or $entries[0].LocalAddress -ne '127.0.0.1') { return }
    # Every request waits for this check: look at the one process that listens, not at all of them (seconds).
    $process = Get-Process -Id ([int]$entries[0].OwningProcess) -ErrorAction SilentlyContinue
    $path = $null
    try { $path = $process.Path } catch {}
    if ($path -and $path.StartsWith($Folder.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) { return $process }
}

function Strata-Python([string]$Folder) {
    $python = Join-Path $Folder 'runtime\python\python.exe'
    $entry = Join-Path $Folder 'runtime\strata.py'
    foreach ($path in @($python, $entry)) {
        Assert-Ordinary $path
        if (-not [IO.File]::Exists($path)) { throw 'DECKAWAY:The staged Strata runtime is missing' }
    }
    return @($python, $entry)
}

function Strata-Environment([string]$Folder, [string]$Key) {
    $data = Join-Path $Folder 'strata'
    $null = [IO.Directory]::CreateDirectory($data)
    return @{STRATA_DATA_DIR=$data; DECKAWAY_MODEL_KEY=$Key; PYTHONUTF8='1'}
}

function Stop-Strata([string]$Folder, [string]$Gpu) {
    $processes = Release-Processes $Folder
    if (-not $processes.Count) { return }
    try {
        $python, $entry = Strata-Python $Folder
        # Strata's own stop lets the engine release the GPU and its pinned memory cleanly.
        $stopper = Start-Native $python @('-E', '-s', '-X', 'utf8', $entry, 'launch', '--stop') $Folder $Gpu (Strata-Environment $Folder '')
        if (-not $stopper.WaitForExit(60000)) { Stop-OwnedProcess $stopper }
    } catch {}
    foreach ($process in Release-Processes $Folder) {
        try { Stop-OwnedProcess $process } catch [InvalidOperationException], [ComponentModel.Win32Exception] {}
    }
    if ((Release-Processes $Folder).Count) { throw 'DECKAWAY:The Strata model did not stop' }
}

function Expected-Patches($Data, $File) {
    $expected = $Data.recipe.model.patch.expected
    if ($expected.PSObject.Properties[$File.name]) { return [int]$expected.($File.name) }
    return 0
}

function Test-Pinned([string]$Path, $Artifact) {
    $sha = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::Open($Path, 'Open', 'Read', 'Read')
    try {
        if ($stream.Length -ne [long]$Artifact.size) { return $false }
        $buffer = New-Object byte[] (4 * 1024 * 1024)
        $timer = [Diagnostics.Stopwatch]::StartNew()
        $done = 0L
        $last = 0
        while (($count = $stream.Read($buffer, 0, $buffer.Length)) -gt 0) {
            $done += $count
            $null = $sha.TransformBlock($buffer, 0, $count, $buffer, 0)
            if ($timer.ElapsedMilliseconds - $last -ge 500) { $last = $timer.ElapsedMilliseconds; Write-NativeProgress 'verify' $done $Artifact.size }
        }
        $null = $sha.TransformFinalBlock($buffer, 0, 0)
        return ([BitConverter]::ToString($sha.Hash)).Replace('-', '') -ieq $Artifact.sha256
    } finally { $stream.Dispose(); $sha.Dispose() }
}

function Get-ModelFile($Artifact, [string]$Destination, $Paths, [bool]$Patched) {
    # A file the owner already has is used only when its SHA-256 is the pinned one. A file that will be patched is
    # copied; any other is hard-linked when it is on the same volume, so it takes no space and is never written.
    foreach ($source in @($Paths)) {
        if ($source -isnot [string] -or -not [IO.Path]::IsPathRooted($source)) { continue }
        try {
            Assert-Ordinary $source
            if (-not [IO.File]::Exists($source) -or ([IO.FileInfo]$source).Length -ne [long]$Artifact.size) { continue }
            if (-not $Patched -and [IO.Path]::GetPathRoot($source) -ieq [IO.Path]::GetPathRoot($Destination)) {
                $linked = $false
                try { $null = New-Item -ItemType HardLink -Path $Destination -Value $source -ErrorAction Stop; $linked = $true } catch {}
                if ($linked) {
                    if (Test-Pinned $Destination $Artifact) { return 'linked' }
                    [IO.File]::Delete($Destination)
                    continue
                }
            }
            $stream = [IO.File]::Open($source, 'Open', 'Read', 'Read')
            try { Copy-Verified $stream $Destination $Artifact 'verify' } finally { $stream.Dispose() }
            return 'copied'
        } catch {
            if ([IO.File]::Exists($Destination)) { [IO.File]::Delete($Destination) }
        }
    }
    # A pack built on the computer has no address: its caller builds it when no copy matched.
    if (-not $Artifact.url) { return '' }
    Save-Download $Artifact $Destination
    return 'downloaded'
}

function Invoke-Patcher([string]$Python, $Data, [string]$Models, [string]$Patches) {
    $patch = $Data.recipe.model.patch
    $writable = @($Data.recipe.model.files | Where-Object { (Expected-Patches $Data $_) -gt 0 } | ForEach-Object { $_.name }) -join ','
    $OutputEncoding = New-Object Text.UTF8Encoding $false
    # Windows PowerShell 5.1 turns a native program's stderr into a terminating error under 'Stop'.
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $lines = @($Data.patcher | & $Python -I -X utf8 - $Models (Join-Path $Patches 'patch.gguf') (Join-Path $Patches 'patch.key') `
                   ([string]$patch.start_layer) ([string]$patch.end_layer) $writable 2>$null)
    } finally { $ErrorActionPreference = $saved }
    if ($LASTEXITCODE -ne 0 -or -not $lines.Count) { throw 'DECKAWAY:The heretic patch could not be applied to the model files' }
    $done = ($lines[-1] | ConvertFrom-Json).patched
    foreach ($file in $Data.recipe.model.files) {
        if ([int]$done.($file.name) -ne (Expected-Patches $Data $file)) {
            throw 'DECKAWAY:The heretic patch did not change the expected tensors. The model files were not used'
        }
    }
}

function Stage-StrataModel($Data, [string]$Folder, [string]$Stage) {
    New-PrivateFolder $Stage
    $script:ProgressPath = Join-Path $Stage 'progress.json'
    try {
        $memory = [long](Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
        if ($memory -lt [long]$Data.recipe.min_ram_mib * 1MB) {
            throw 'DECKAWAY:This model needs a Windows computer with 128 GB of RAM'
        }
        $patch = $Data.recipe.model.patch
        $needed = [long]$Data.recipe.model.size + [long]$patch.file.size
        foreach ($part in $Data.recipe.runtime.artifacts) { $needed += 3 * [long]$part.size }
        $volume = [IO.Path]::GetPathRoot($Stage)
        foreach ($file in @($Data.recipe.model.files) + @($patch.file)) {
            # What will be hard-linked from the owner's copy on this volume takes no space.
            $local = @(@($Data.reuse.($file.name)) | Where-Object { $_ -is [string] -and [IO.Path]::GetPathRoot($_) -ieq $volume })
            if ((Expected-Patches $Data $file) -eq 0 -and $local.Count) {
                $needed -= [long]$file.size
            }
        }
        if ((New-Object IO.DriveInfo([IO.Path]::GetPathRoot($Stage))).AvailableFreeSpace -lt $needed) {
            throw 'DECKAWAY:The Windows inference volume does not have enough free space (the model needs about 120 GB)'
        }
        $archives = @()
        foreach ($part in $Data.recipe.runtime.artifacts) {
            $path = Join-Path $Stage ('runtime-' + $archives.Count + '.zip')
            Save-Download $part $path
            $archives += $path
        }
        Write-NativeProgress 'unpack'
        Expand-PinnedZip $archives (Join-Path $Stage 'runtime')
        foreach ($archive in $archives) { [IO.File]::Delete($archive) }
        $python, $entry = Strata-Python $Stage
        Write-NativeProgress 'preflight'
        $check = Start-Native $python @('-E', '-s', '-c', 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)') $Stage $Data.gpu
        if (-not $check.WaitForExit(30000)) { Stop-OwnedProcess $check; throw 'DECKAWAY:The Strata runtime check timed out' }
        if ($check.ExitCode -ne 0) { throw 'DECKAWAY:The Strata runtime could not start. Install the x64 Microsoft Visual C++ Redistributable' }
        $models = Join-Path $Stage 'model'
        $patches = Join-Path $Stage 'patch'
        $null = [IO.Directory]::CreateDirectory($models)
        $null = [IO.Directory]::CreateDirectory($patches)
        foreach ($file in $Data.recipe.model.files) {
            $null = Get-ModelFile $file (Join-Path $models (Safe-ZipPath $file.name)) $Data.reuse.($file.name) ((Expected-Patches $Data $file) -gt 0)
        }
        $null = Get-ModelFile $patch.file (Join-Path $patches 'patch.gguf') $Data.reuse.($patch.file.name) $false
        Save-Download $patch.key (Join-Path $patches 'patch.key')
        Write-NativeProgress 'patch'
        Invoke-Patcher $python $Data $models $patches
        Remove-Item -LiteralPath $patches -Force -Recurse
        $port = Windows-Port $Data.reserved
        $manifest = @{engine='strata';executable='runtime\python\python.exe';port=$port}
        Write-NativeText (Join-Path $Stage 'release.json') ($manifest | ConvertTo-Json -Compress)
        Write-NativeText (Join-Path $Stage 'api-key') ([string]$Data.key + [Environment]::NewLine)
        [IO.Directory]::Move($Stage, $Folder)
        return @{port=$port}
    } catch {
        if ([IO.Directory]::Exists($Stage)) { Remove-Item -LiteralPath $Stage -Force -Recurse }
        throw
    }
}

function Start-Strata($Data, [string]$Folder, [string]$Key) {
    $Data.port = Usable-Port $Data $Folder
    $python, $entry = Strata-Python $Folder
    $arguments = @('-E', '-s', '-X', 'utf8', $entry, 'launch', '--model-path', (Join-Path $Folder 'model'),
                   '--custom-label', $Data.label) + @($Data.args) +
                 @('--access', 'local', '--port', [string]$Data.port, '--api-key-env', 'DECKAWAY_MODEL_KEY', '--yes', '--no-tui')
    $launcher = Start-Native $python $arguments $Folder $Data.gpu (Strata-Environment $Folder $Key)
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalMinutes -lt [int]$Data.minutes) {
        $process = Release-Listener $Folder $Data.port
        if ($process) { return $process }
        if ($launcher.HasExited -and $launcher.ExitCode -ne 0) {
            Stop-Strata $Folder $Data.gpu
            throw 'DECKAWAY:Strata could not start the model. Close programs that use the GPU or much RAM and retry'
        }
        Start-Sleep -Seconds 2
    }
    Stop-Strata $Folder $Data.gpu
    throw 'DECKAWAY:The Strata model did not start in time'
}

function Run-StrataOperation($Data, [string]$Folder, [string]$Stage) {
    $process = Release-Listener $Folder $Data.port
    if ($Data.action -eq 'inspect') {
        return @{running=[bool]($process -and (Owns-WindowsListener $process $Data.port));owned=[bool]($process -or (Release-Processes $Folder).Count)}
    }
    if ($Data.action -in 'stop', 'cleanup') {
        Stop-Strata $Folder $Data.gpu
        if ($Data.action -eq 'cleanup') {
            foreach ($path in @($Stage, $Folder)) {
                if ([IO.Directory]::Exists($path)) { Remove-Item -LiteralPath $path -Force -Recurse }
            }
        }
        return @{running=$false}
    }
    if ($Data.action -ne 'start') { throw 'DECKAWAY:Unknown Windows model action' }
    $manifest = Read-NativeJson (Join-Path $Folder 'release.json')
    if ($manifest.port -ne $Data.port) { throw 'DECKAWAY:The saved Windows model port changed' }
    $keyPath = Join-Path $Folder 'api-key'
    Assert-Ordinary $keyPath
    $key = [IO.File]::ReadAllText($keyPath).Trim()
    if ($key -cnotmatch '^[a-f0-9]{64}$') { throw 'DECKAWAY:The Windows model key file is invalid' }
    if (-not $process) { $process = Start-Strata $Data $Folder $key }
    Test-NativeModel $process $Data.port $key $Data.model $Data.smoke $true
    return @{running=$true;key=$key;port=$Data.port}
}
"""
