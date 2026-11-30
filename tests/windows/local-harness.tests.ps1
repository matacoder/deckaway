param(
    [Parameter(Mandatory=$true)][string]$PreparePath,
    [Parameter(Mandatory=$true)][string]$RunPath
)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -ne 'Desktop' -or $PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) {
    throw 'Run this fixture with Windows PowerShell 5.1'
}

function Check([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }
}

$oldData = $env:LOCALAPPDATA
$oldPath = $env:Path
$oldLocation = Get-Location
$root = Join-Path $env:TEMP ('deckaway-harness-' + [Guid]::NewGuid().ToString('N'))
try {
    $env:LOCALAPPDATA = $root
    $null = [IO.Directory]::CreateDirectory($root)
    $programs = Join-Path $root 'fake agents'
    $null = [IO.Directory]::CreateDirectory($programs)
    foreach ($agent in @('claude','pi')) {
        [IO.File]::WriteAllText((Join-Path $programs ($agent + '.cmd')), '@echo off' + "`r`n" + 'echo %*' + "`r`n")
    }
    $env:Path = $programs + ';' + $env:Path
    $project = Join-Path $root 'my project'
    $null = [IO.Directory]::CreateDirectory($project)
    $binding = 'a' * 24
    $id = '123e4567-e89b-42d3-a456-426614174000'
    $token = 'b' * 64
    $prepare = [ScriptBlock]::Create([IO.File]::ReadAllText((Resolve-Path $PreparePath)))
    $run = [ScriptBlock]::Create([IO.File]::ReadAllText((Resolve-Path $RunPath)))
    . $run

    # The supplied programs only capture flags. The relay verifier is covered separately.
    function Test-LocalRelay([int]$Port, [string]$Token) {
        return $Port -eq 32100 -and $Token -ceq ('b' * 64)
    }

    foreach ($agent in @('claude','pi')) {
        $launch = [Guid]::NewGuid().ToString('N')
        $DeckAwayPayload = @{
            agent=$agent; binding=$binding; launch=$launch
            settings=@{env=@{CLAUDE_CODE_MAX_CONTEXT_TOKENS='131072'}}
            mcp=@{mcpServers=@{}}
            models=@{providers=@{}}
            launchData=@{agent=$agent; project=$project; sid=$id; resume=$true; skip=$false
                model='qwen/qwen3.8-27b'; port=32100; token=$token; tools='Read,Write'; search=$false}
        }
        Check ((& $prepare).ready) 'The Windows launch configuration was not prepared'
        Check ((& $prepare).ready) 'The existing Windows launch configuration was not replaced'
        $folder = Join-Path $root ('DeckAway\agent-config\' + $binding)
        $acl = Get-Acl -LiteralPath $folder
        Check $acl.AreAccessRulesProtected 'The agent folder still inherits permissions'
        $allowed = @([Security.Principal.WindowsIdentity]::GetCurrent().User.Value, 'S-1-5-18')
        foreach ($rule in $acl.Access) {
            $sid = $rule.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value
            Check ($sid -in $allowed) 'The private folder grants access to another principal'
        }
        if ($agent -eq 'pi') {
            $sessions = Join-Path $folder 'sessions'
            # Windows can spell the same file differently (such as an 8.3 TEMP directory).
            # Include an alias here even on machines where TEMP uses only long names.
            $file = [IO.Path]::Combine($sessions, '.', ('then_' + $id + '.jsonl'))
            [IO.File]::WriteAllText($file, (@{type='session'; id=$id; cwd=$project} | ConvertTo-Json -Compress))
            $found = Find-PiSession $sessions $id $project
            $expectedPath = (Get-Item -LiteralPath $file).FullName
            Check ((Get-Item -LiteralPath $found).FullName -eq $expectedPath) 'Pi exact conversation was not found'
            $refused = $false
            try { $null = Find-PiSession $sessions $id $root } catch { $refused = $true }
            Check $refused 'Pi accepted a transcript from another project'
            $duplicate = Join-Path $sessions ('also_' + $id + '.jsonl')
            Copy-Item -LiteralPath $file -Destination $duplicate
            $refused = $false
            try { $null = Find-PiSession $sessions $id $project } catch { $refused = $true }
            Check $refused 'Pi accepted an ambiguous transcript'
            Remove-Item -LiteralPath $duplicate
        }
        $arguments = (Start-LocalAgent $binding $launch) -join ' '
        if ($agent -eq 'claude') {
            Check ($arguments -match ('--resume ' + $id)) 'Claude did not resume the exact conversation'
            Check ($arguments -match '--strict-mcp-config') 'Claude did not isolate its MCP settings'
        } else {
            Check ($arguments -match '--session ') 'Pi did not resume the exact transcript'
            Check ($arguments.Contains($found)) 'Pi was not given the verified transcript path'
        }
        Check (-not $arguments.Contains($token)) 'The relay token appeared in the program arguments'
        Check (-not (Test-Path -LiteralPath (Join-Path $folder ('launch-' + $launch + '.json')))) 'The one-use launch secret was retained'
    }
    Write-Host 'Windows local agent fixture passed'
} finally {
    Set-Location -LiteralPath $oldLocation.Path
    $env:LOCALAPPDATA = $oldData
    $env:Path = $oldPath
    Remove-Item -LiteralPath $root -Recurse -Force
}
