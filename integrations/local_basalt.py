"""Windows PowerShell for recipes served by Basalt (`engine: basalt`).

The release holds ildargiv's portable sm_86 build with the files its zip lacks, Python's embeddable package with the
server's wheels unpacked into it (no pip, nothing installed system-wide) and the model. At each start Basalt gets a
config with a private port and the release's key file; `basalt_gate.py` holds the model's port and admits a few
generations at a time. Every process lives under the release folder, so a process is ours exactly when its
executable is there (`Release-Processes`). Appended to `local_windows._SCRIPT`; uses that script's helpers.
"""
from pathlib import Path

GATE = Path(__file__).with_name("basalt_gate.py").read_text(encoding="ascii")

SCRIPT = r"""
function Basalt-Python([string]$Folder) {
    $python = Join-Path $Folder 'runtime\python\python.exe'
    Assert-Ordinary $python
    if (-not [IO.File]::Exists($python)) { throw 'DECKAWAY:The staged Basalt runtime is missing' }
    return $python
}

function Stop-Basalt([string]$Folder) {
    foreach ($process in Release-Processes $Folder) {
        try { Stop-OwnedProcess $process } catch [InvalidOperationException], [ComponentModel.Win32Exception] {}
    }
    if ((Release-Processes $Folder).Count) { throw 'DECKAWAY:The Basalt model did not stop' }
}

function Save-Pinned($Artifacts, [string]$Folder) {
    $paths = @()
    foreach ($artifact in @($Artifacts)) {
        $path = Join-Path $Folder ([string]$paths.Count + '.zip')
        Save-Download $artifact $path
        $paths += $path
    }
    return $paths
}

function Stage-BasaltModel($Data, [string]$Folder, [string]$Stage) {
    New-PrivateFolder $Stage
    $script:ProgressPath = Join-Path $Stage 'progress.json'
    try {
        $runtime = $Data.recipe.runtime
        $model = @($Data.recipe.model.files)[0]
        $needed = 0L
        foreach ($part in @($runtime.artifacts) + @($runtime.python) + @($runtime.wheels)) { $needed += 3 * [long]$part.size }
        $volume = [IO.Path]::GetPathRoot($Stage)
        # A copy the owner already has on this volume is hard-linked and takes no space.
        $local = @(@($Data.reuse.($model.name)) | Where-Object { $_ -is [string] -and [IO.Path]::GetPathRoot($_) -ieq $volume })
        if (-not $local.Count) { $needed += [long]$model.size }
        if ((New-Object IO.DriveInfo($volume)).AvailableFreeSpace -lt $needed) {
            throw 'DECKAWAY:The Windows inference volume does not have enough free space (the model needs about 36 GB)'
        }
        $downloads = Join-Path $Stage 'downloads'
        $runtimeFolder = Join-Path $Stage 'runtime'
        $python = Join-Path $runtimeFolder 'python'
        $null = [IO.Directory]::CreateDirectory($downloads)
        $engine = Save-Pinned $runtime.artifacts (Join-Path $downloads 'engine')
        $pythonZip = Save-Pinned $runtime.python (Join-Path $downloads 'python')
        $wheels = Save-Pinned $runtime.wheels (Join-Path $downloads 'wheel')
        Write-NativeProgress 'unpack_basalt'
        Expand-PinnedZip $engine $runtimeFolder
        Expand-PinnedZip $pythonZip $python
        Expand-PinnedZip $wheels (Join-Path $python 'Lib\site-packages')
        Remove-Item -LiteralPath $downloads -Force -Recurse
        $root = Join-Path $runtimeFolder (Safe-ZipPath $runtime.root)
        $exe = Join-Path $root 'bin\basalt.exe'
        if (-not [IO.File]::Exists($exe)) { throw 'DECKAWAY:The Basalt archive does not contain bin\basalt.exe' }
        foreach ($file in $runtime.files) {
            $target = Join-Path $root (Safe-ZipPath $file.path)
            if ([IO.File]::Exists($target)) { throw 'DECKAWAY:The Basalt archive changed: it already has a file DeckAway adds' }
            $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
            Save-Download $file $target
        }
        # The embeddable package reads its search path from this file only: site-packages holds the unpacked wheels,
        # and Basalt runs `python -m serve.server`, which an embedded Python finds only on this path, not in the cwd.
        $paths = @('python313.zip', '.', 'Lib\site-packages', ('..\' + (Safe-ZipPath $runtime.root)), 'import site')
        Write-NativeText (Join-Path $python (Safe-ZipPath $runtime.python.pth)) (($paths -join "`r`n") + "`r`n")
        Write-NativeProgress 'preflight'
        $imports = 'import numpy, jinja2, markupsafe, regex, yaml, tqdm, PIL, pypdf, psutil, serve'
        $check = Start-Native (Basalt-Python $Stage) @('-I', '-c', $imports) $Stage $Data.gpu
        if (-not $check.WaitForExit(120000)) { Stop-OwnedProcess $check; throw 'DECKAWAY:The Basalt Python check timed out' }
        if ($check.ExitCode -ne 0) { throw 'DECKAWAY:The Basalt Python could not load its packages. Install the x64 Microsoft Visual C++ Redistributable' }
        $models = Join-Path $Stage 'model'
        $null = [IO.Directory]::CreateDirectory($models)
        $null = Get-ModelFile $model (Join-Path $models (Safe-ZipPath $model.name)) $Data.reuse.($model.name) $false
        Write-NativeText (Join-Path $Stage 'basalt_gate.py') ([string]$Data.gate)
        $port = Windows-Port $Data.reserved
        $manifest = @{engine='basalt';executable=$exe.Substring($Stage.Length + 1);model=('model\' + (Safe-ZipPath $model.name));port=$port}
        Write-NativeText (Join-Path $Stage 'release.json') ($manifest | ConvertTo-Json -Compress)
        Write-NativeText (Join-Path $Stage 'api-key') ([string]$Data.key + [Environment]::NewLine)
        [IO.Directory]::Move($Stage, $Folder)
        return @{port=$port}
    } catch {
        if ([IO.Directory]::Exists($Stage)) { Remove-Item -LiteralPath $Stage -Force -Recurse }
        throw
    }
}

function Write-BasaltConfig($Data, [string]$Folder, $Manifest, [int]$Inner) {
    $entry = [ordered]@{model=(Join-Path $Folder (Safe-ZipPath $Manifest.model));alias=$Data.model;gpu='0'}
    foreach ($setting in $Data.basalt.model.PSObject.Properties) { $entry[$setting.Name] = $setting.Value }
    $config = [ordered]@{version=2;models=@($entry);engine=$Data.basalt.engine;server=[ordered]@{host='127.0.0.1';port=$Inner}}
    $path = Join-Path $Folder 'basalt.json'
    Write-NativeText $path ($config | ConvertTo-Json -Depth 6)
    return $path
}

function Start-Basalt($Data, [string]$Folder, [string]$Key) {
    $Data.port = Usable-Port $Data $Folder
    $manifest = Read-NativeJson (Join-Path $Folder 'release.json')
    $exe = Join-Path $Folder (Safe-ZipPath $manifest.executable)
    Assert-Ordinary $exe
    if (-not [IO.File]::Exists($exe) -or [IO.Path]::GetFileName($exe) -ine 'basalt.exe') { throw 'DECKAWAY:The staged Basalt runtime is missing' }
    $python = Basalt-Python $Folder
    # Basalt itself listens on a private port; the gate holds the model's port.
    $inner = Windows-Port (@($Data.reserved) + @($Data.port))
    $config = Write-BasaltConfig $Data $Folder $manifest $inner
    $server = Start-Native $exe @('serve', '--config', $config, '--python', $python, '--api-key-file', (Join-Path $Folder 'api-key')) `
                           $Folder $Data.gpu @{PYTHONUTF8='1'}
    $gate = Start-Native $python @('-I', (Join-Path $Folder 'basalt_gate.py'), '--listen', [string]$Data.port, '--upstream',
                                   [string]$inner, '--limit', [string]$Data.basalt.limit) $Folder $Data.gpu
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalMinutes -lt [int]$Data.minutes) {
        if (($server.HasExited -and $server.ExitCode -ne 0) -or -not (Release-Processes $Folder | Where-Object { $_.Id -ne $gate.Id })) {
            Stop-Basalt $Folder
            throw 'DECKAWAY:Basalt could not start the model. Close programs that use the GPU and retry'
        }
        if ($gate.HasExited) { Stop-Basalt $Folder; throw 'DECKAWAY:The Basalt gate could not start' }
        try {
            $null = Native-Request $inner '/v1/models' $Key
            $process = Release-Listener $Folder $Data.port
            if ($process) { return $process }
        } catch [Net.WebException] {}
        Start-Sleep -Seconds 2
    }
    Stop-Basalt $Folder
    throw 'DECKAWAY:The Basalt model did not start in time'
}

function Run-BasaltOperation($Data, [string]$Folder, [string]$Stage) {
    $process = Release-Listener $Folder $Data.port
    if ($Data.action -eq 'inspect') {
        return @{running=[bool]($process -and (Owns-WindowsListener $process $Data.port));owned=[bool](Release-Processes $Folder).Count}
    }
    if ($Data.action -in 'stop', 'cleanup') {
        Stop-Basalt $Folder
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
        # A gate or server left from an interrupted start holds nothing worth keeping.
        Stop-Basalt $Folder
        $process = Start-Basalt $Data $Folder $key
    }
    Test-NativeModel $process $Data.port $key $Data.model $Data.smoke $true
    return @{running=$true;key=$key;port=$Data.port}
}
"""
