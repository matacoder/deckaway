# Windows PowerShell 5.1 entry point. Run in the parent agent's project directory.
$ErrorActionPreference = 'Stop'
$env:PSModulePath = [IO.Path]::Combine($PSHOME,'Modules') + [IO.Path]::PathSeparator + $env:PSModulePath
$arguments = @($args)
$python = $null
try {
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $task = Get-ScheduledTask -TaskName ('DeckAway Native ' + $sid) -TaskPath '\' -ErrorAction SilentlyContinue
    if ($task -and $task.Actions.Count -eq 1 -and $task.Actions[0].Arguments -eq '-m integrations.windows_native run') {
        $versions = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'DeckAway\versions')).TrimEnd('\') + '\'
        $executable = [IO.Path]::GetFullPath($task.Actions[0].Execute)
        if ($executable.StartsWith($versions, [StringComparison]::OrdinalIgnoreCase) -and
                $executable.Substring($versions.Length) -match '^app-[a-f0-9]{32}\\python\\pythonw\.exe$') {
            $candidate = Join-Path ([IO.Path]::GetDirectoryName($executable)) 'python.exe'
            $parents = @($versions.TrimEnd('\'), [IO.Path]::GetDirectoryName(
                [IO.Path]::GetDirectoryName($candidate)), [IO.Path]::GetDirectoryName($candidate), $candidate)
            $safe = $true
            foreach ($item in $parents) {
                if ((Get-Item -LiteralPath $item -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { $safe = $false }
            }
            if ($safe) { $python = $candidate }
        }
    }
} catch { $python = $null }
if (-not $python) {
    $python = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike '*\Microsoft\WindowsApps\*' } |
        Select-Object -First 1 -ExpandProperty Source
}
$encoding = New-Object Text.UTF8Encoding $false
[Console]::OutputEncoding = $encoding
$OutputEncoding = $encoding
if ($python) {
    $client = Join-Path $PSScriptRoot 'local.py'
    if ($MyInvocation.ExpectingInput) { $input | & $python $client @arguments }
    else { & $python $client @arguments }
    exit $LASTEXITCODE
}
$client = Join-Path $PSScriptRoot 'local-legacy.ps1'
if ($MyInvocation.ExpectingInput) { $input | & $client @arguments }
else { & $client @arguments }
exit $LASTEXITCODE
