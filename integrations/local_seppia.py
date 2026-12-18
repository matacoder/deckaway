"""Windows recipes served by Seppia (`engine: seppia`) and the PowerShell that installs and runs them.

One `seppia.exe` with its CUDA libraries reads stock GGUF files and drafts with DFlash2: no Python, no converter and
no gate, it queues requests itself. Its process lives under the release folder, so `Release-Processes` finds it.
A single-file model the owner keeps on another volume is served from where it is after its SHA-256 check, never
copied: such files are tens of gigabytes. The manifest records its size and time, and each start compares them.
Appended to `local_windows._SCRIPT`; uses that script's helpers.
"""
from .local_basalt_recipes import MIN_VRAM_MIB, _artifact, _hf

_SOURCE = 'https://github.com/matacoder/3090-ai-recepts/blob/dc166cce1e83f352977d613f6f353199521c8b5c/findings/seppia.md'
_VERSION = '0.7.0'
_CONTEXT, _QUEUE = 262144, 32
_HERETIC_REPO, _HERETIC_REVISION = 'synthetic0x/Qwen4-35B-A3B-Heretic-GGUF', '92d5a6c6dd014ae2b13dfb5a29a1e192dcf483f5'
_QWEN4_REPO, _QWEN4_REVISION = 'unsloth/Qwen4-35B-A3B-GGUF', '3260a77d6f04ad2a5b227b1915b6a1d148140fad'
_DRAFT_REPO, _DRAFT_REVISION = 'RadixArk/Qwen4-35B-A3B-Dflash2', '162f0a55c9d0649a91eaf7d4514df15f6c5c95c8'


def _recipe(recipe_id, name, files, **model):
    download = f'https://github.com/sfumato-ai/seppia/releases/download/v{_VERSION}'
    return {
        'id': recipe_id,
        'name': name,
        'version': 1,
        'engine': 'seppia',
        'sources': {'windows': _SOURCE},
        'min_vram_mib': MIN_VRAM_MIB,
        'start_minutes': 10,
        # The server gets the first file; it finds the other shards beside it.
        'model': {**model, 'filename': files[0]['name'], 'url': files[0]['url'], 'sha256': files[0]['sha256'],
                  'size': sum(file['size'] for file in files), 'files': files},
        'runtime': {
            'name': 'Seppia', 'version': _VERSION, 'executable': 'seppia.exe',
            'artifacts': [_artifact(f'{download}/seppia-windows-x86_64-cu134.zip',
                                    '97a28fb28d96733ba9d960a4210e58d3d3d2e48f79b1a1725af455deb3ef68d1', 637422845)],
        },
        'draft': [_hf(_DRAFT_REPO, _DRAFT_REVISION, 'config.json',
                      '62812584d0cb5a1824a8141d7996cd546a97df952fe785a8e6e0c07e96a0801f', 2072),
                  _hf(_DRAFT_REPO, _DRAFT_REVISION, 'model.safetensors',
                      '50dd263ecee4e8e8ec26c1a7c3d3b9630450305483c35cad2f4b60cb7ad3dc9d', 790326352)],
        # It answers one request at a time, the rest wait: even so four agents together get twice Basalt's speed.
        'parameters': {'context': _CONTEXT, 'parallel': 1, 'kv_cache': 'int8', 'mtp': 0, 'queue': _QUEUE},
        # Model, draft, port, name and key are the manager's. The GPU profile is detected (3090, 4090).
        'args': ['--drafter', 'hybrid', '--quant', 'kv=int8', '--embed-host', '--ctx', str(_CONTEXT),
                 '--max-queue', str(_QUEUE)],
    }


def qwen4_heretic():
    """Qwen4-35B-A3B without refusals (4 of 40 refused), IQ4_XS: 430-690 tok/s on code, 160 on Russian prose."""
    return _recipe('qwen4-35b-a3b-heretic-seppia-256k-v1', 'Qwen4 35B-A3B Heretic · Seppia · 256K',
                   [_hf(_HERETIC_REPO, _HERETIC_REVISION, 'Qwen4-35B-A3B-Heretic-IQ4_XS.gguf',
                        '373c2a88aaba35819235feec0d790a98c5eb8502417595c8d75e62908a00e382', 33578446560)],
                   repo=_HERETIC_REPO, revision=_HERETIC_REVISION, alias='qwen4-35b-a3b-heretic-seppia')


def qwen4():
    """The stock Qwen4-35B-A3B, UD-IQ4_XS: 510-540 tok/s on code (the draft model was trained on it)."""
    shards = (('1', '9ac1d6d207656af457571f7acd06896f0af1a71c40cd14ea1c99d2c1d2bd1832', 20516282464),
              ('2', '419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4', 11520258240))
    return _recipe('qwen4-35b-a3b-seppia-256k-v1', 'Qwen4 35B-A3B · Seppia · 256K',
                   [_hf(_QWEN4_REPO, _QWEN4_REVISION, f'UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-0000{part}-of-00002.gguf', sha256, size)
                    for part, sha256, size in shards],
                   repo=_QWEN4_REPO, revision=_QWEN4_REVISION, alias='qwen4-35b-a3b-seppia')


SCRIPT = r"""
function Stop-Seppia([string]$Folder) {
    foreach ($process in Release-Processes $Folder) {
        try { Stop-OwnedProcess $process } catch [InvalidOperationException], [ComponentModel.Win32Exception] {}
    }
    if ((Release-Processes $Folder).Count) { throw 'DECKAWAY:The Seppia model did not stop' }
}

function Served-InPlace($Data, [string]$Volume) {
    # The owner's copies of a single-file model on other volumes.
    $files = @($Data.recipe.model.files)
    if ($files.Count -ne 1) { return @() }
    $paths = @($Data.reuse.($files[0].name) | Where-Object { $_ -is [string] -and [IO.Path]::IsPathRooted($_) })
    if (@($paths | Where-Object { [IO.Path]::GetPathRoot($_) -ieq $Volume }).Count) { return @() }
    return $paths
}

function File-Stamp([string]$Path) {
    $item = [IO.FileInfo]$Path
    return [string]$item.Length + ':' + [string]$item.LastWriteTimeUtc.Ticks
}

function Place-SeppiaModel($Data, [string]$Stage) {
    $files = @($Data.recipe.model.files)
    foreach ($path in @(Served-InPlace $Data ([IO.Path]::GetPathRoot($Stage)))) {
        try {
            Assert-Ordinary $path
            $stamp = File-Stamp $path
            if ((Test-Pinned $path $files[0]) -and (File-Stamp $path) -ceq $stamp) { return @{model=$path;stamp=$stamp} }
        } catch {}
    }
    $models = Join-Path $Stage 'model'
    $null = [IO.Directory]::CreateDirectory($models)
    foreach ($file in $files) {
        $null = Get-ModelFile $file (Join-Path $models (Safe-ZipPath $file.name)) $Data.reuse.($file.name) $false
    }
    return @{model=('model\' + (Safe-ZipPath $files[0].name));stamp=''}
}

function Seppia-Space($Data, [string]$Volume) {
    $needed = 0L
    foreach ($part in $Data.recipe.runtime.artifacts) { $needed += 3 * [long]$part.size }
    foreach ($file in $Data.recipe.draft) { $needed += [long]$file.size }
    if (@(Served-InPlace $Data $Volume).Count) { return $needed }
    foreach ($file in $Data.recipe.model.files) { if (-not (Local-Copy $Data $file $Volume)) { $needed += [long]$file.size } }
    return $needed
}

function Stage-SeppiaModel($Data, [string]$Folder, [string]$Stage) {
    New-PrivateFolder $Stage
    $script:ProgressPath = Join-Path $Stage 'progress.json'
    try {
        $volume = [IO.Path]::GetPathRoot($Stage)
        $needed = Seppia-Space $Data $volume
        if ((New-Object IO.DriveInfo($volume)).AvailableFreeSpace -lt $needed) {
            $gb = [Math]::Ceiling($needed / 1GB)
            throw ('DECKAWAY:The Windows inference volume does not have enough free space (the model needs about ' + $gb + ' GB)')
        }
        $downloads = Join-Path $Stage 'downloads'
        $runtime = Join-Path $Stage 'runtime'
        $archives = Save-Pinned $Data.recipe.runtime.artifacts $downloads
        Write-NativeProgress 'unpack_seppia'
        Expand-PinnedZip $archives $runtime
        Remove-Item -LiteralPath $downloads -Force -Recurse
        $found = @(Get-ChildItem -LiteralPath $runtime -Filter 'seppia.exe' -File -Recurse)
        if ($found.Count -ne 1) { throw 'DECKAWAY:The Seppia archive requires exactly one seppia.exe' }
        $exe = $found[0].FullName
        Write-NativeProgress 'preflight'
        $check = Start-Native $exe @('--version') $Stage $Data.gpu
        if (-not $check.WaitForExit(60000)) { Stop-OwnedProcess $check; throw 'DECKAWAY:The Seppia version check timed out' }
        if ($check.ExitCode -ne 0) {
            throw 'DECKAWAY:Seppia could not load. Update the NVIDIA driver (580 or later) and install the x64 Microsoft Visual C++ Redistributable'
        }
        $draft = Join-Path $Stage 'draft'
        $null = [IO.Directory]::CreateDirectory($draft)
        foreach ($file in $Data.recipe.draft) { Save-Download $file (Join-Path $draft (Safe-ZipPath $file.name)) }
        $placed = Place-SeppiaModel $Data $Stage
        $port = Windows-Port $Data.reserved
        $manifest = @{engine='seppia';executable=$exe.Substring($Stage.Length + 1);model=$placed.model;stamp=$placed.stamp;port=$port}
        Write-NativeText (Join-Path $Stage 'release.json') ($manifest | ConvertTo-Json -Compress)
        Write-NativeText (Join-Path $Stage 'api-key') ([string]$Data.key + [Environment]::NewLine)
        [IO.Directory]::Move($Stage, $Folder)
        return @{port=$port}
    } catch {
        if ([IO.Directory]::Exists($Stage)) { Remove-Item -LiteralPath $Stage -Force -Recurse }
        throw
    }
}

function Seppia-Model([string]$Folder, $Manifest) {
    if (-not $Manifest.stamp) { return Join-Path $Folder (Safe-ZipPath $Manifest.model) }
    $path = [string]$Manifest.model
    Assert-Ordinary $path
    if (-not [IO.File]::Exists($path)) {
        throw 'DECKAWAY:The model file is not where it was. Connect its drive or put the file back, or install the model again'
    }
    if ((File-Stamp $path) -cne $Manifest.stamp) { throw 'DECKAWAY:The model file changed since it was checked. Install the model again' }
    return $path
}

function Start-Seppia($Data, [string]$Folder) {
    $manifest = Read-NativeJson (Join-Path $Folder 'release.json')
    $model = Seppia-Model $Folder $manifest
    $Data.port = Usable-Port $Data $Folder
    $exe = Join-Path $Folder (Safe-ZipPath $manifest.executable)
    Assert-Ordinary $exe
    if (-not [IO.File]::Exists($exe) -or [IO.Path]::GetFileName($exe) -ine 'seppia.exe') { throw 'DECKAWAY:The staged Seppia runtime is missing' }
    $arguments = @('serve', $model) + @($Data.args) +
                 @('--drafter-path', (Join-Path $Folder 'draft'), '--qcache-dir', (Join-Path $Folder 'cache'),
                   '--host', '127.0.0.1', '--port', [string]$Data.port, '--cors-origin', 'off', '--model-id', $Data.model,
                   '--api-key-file', (Join-Path $Folder 'api-key'), '--no-banner')
    $server = Start-Native $exe $arguments $Folder $Data.gpu
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalMinutes -lt [int]$Data.minutes) {
        $process = Release-Listener $Folder $Data.port
        if ($process) { return $process }
        if ($server.HasExited) { throw 'DECKAWAY:Seppia could not start the model. Close programs that use the GPU and retry' }
        Start-Sleep -Seconds 1
    }
    Stop-Seppia $Folder
    throw 'DECKAWAY:The Seppia model did not start in time'
}

function Run-SeppiaOperation($Data, [string]$Folder, [string]$Stage) {
    $process = Release-Listener $Folder $Data.port
    if ($Data.action -eq 'inspect') {
        return @{running=[bool]($process -and (Owns-WindowsListener $process $Data.port));owned=[bool]($process -or (Release-Processes $Folder).Count)}
    }
    if ($Data.action -in 'stop', 'cleanup') {
        Stop-Seppia $Folder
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
    if (-not $process) {
        # A server left from an interrupted start holds nothing worth keeping.
        Stop-Seppia $Folder
        $process = Start-Seppia $Data $Folder
    }
    Test-NativeModel $process $Data.port $key $Data.model $Data.smoke $true
    return @{running=$true;key=$key;port=$Data.port}
}
"""
