"""Launch local Claude Code and Pi in Windows using DeckAway's authenticated model relay."""
import re
import secrets

from .local_windows import invoke
from .pi import model_config
from .relay import IDENTITY, read_json
from .windows import FRESH_PATH, RUNNABLE, SID, quote, to_windows

LOCAL_TOOLS = 'Bash,Read,Edit,Write,Glob,Grep,AskUserQuestion,EnterPlanMode,ExitPlanMode'

_PATHS = r"""
function Assert-HarnessPath([string]$Path) {
    if (Test-Path -LiteralPath $Path) {
        $item = Get-Item -LiteralPath $Path -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'DECKAWAY:The local agent folder contains a reparse point'
        }
    }
}
function Open-HarnessFolder([string]$Binding, [bool]$Create) {
    if ($Binding -cnotmatch '^[a-f0-9]{24}$' -or -not $env:LOCALAPPDATA) {
        throw 'DECKAWAY:Invalid Windows local agent configuration'
    }
    Assert-HarnessPath $env:LOCALAPPDATA
    $deck = Join-Path $env:LOCALAPPDATA 'DeckAway'
    $root = Join-Path $deck 'agent-config'
    $folder = Join-Path $root $Binding
    foreach ($path in @($deck, $root, $folder)) { Assert-HarnessPath $path }
    if ($Create) {
        $null = [IO.Directory]::CreateDirectory($root)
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
        if ([IO.Directory]::Exists($folder)) { [IO.Directory]::SetAccessControl($folder, $acl) }
        else { $null = [IO.Directory]::CreateDirectory($folder, $acl) }
    }
    if (-not [IO.Directory]::Exists($folder)) { throw 'DECKAWAY:The local agent folder is missing' }
    return $folder
}
function Write-HarnessFile([string]$Path, [string]$Text) {
    Assert-HarnessPath $Path
    $temporary = $Path + '.' + [Guid]::NewGuid().ToString('N')
    try {
        [IO.File]::WriteAllText($temporary, $Text, (New-Object Text.UTF8Encoding $false))
        if ([IO.File]::Exists($Path)) { [IO.File]::Replace($temporary, $Path, [NullString]::Value) }
        else { [IO.File]::Move($temporary, $Path) }
    } finally {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }
}
"""

PREPARE = _PATHS + r"""
$config = $DeckAwayPayload
if ($config.launch -cnotmatch '^[a-f0-9]{32}$') { throw 'DECKAWAY:Invalid Windows agent launch' }
$folder = Open-HarnessFolder $config.binding $true
if ($config.agent -eq 'pi') {
    $sessions = Join-Path $folder 'sessions'
    Assert-HarnessPath $sessions
    $null = [IO.Directory]::CreateDirectory($sessions)
    Write-HarnessFile (Join-Path $folder 'models.json') ($config.models | ConvertTo-Json -Depth 12 -Compress)
    if ($config.extension) { Write-HarnessFile (Join-Path $folder 'search.ts') $config.extension }
} else {
    Write-HarnessFile (Join-Path $folder 'settings.json') ($config.settings | ConvertTo-Json -Depth 12 -Compress)
    Write-HarnessFile (Join-Path $folder 'mcp.json') ($config.mcp | ConvertTo-Json -Depth 12 -Compress)
}
Write-HarnessFile (Join-Path $folder ('launch-' + $config.launch + '.json')) ($config.launchData | ConvertTo-Json -Depth 4 -Compress)
@{ready=$true}
"""

RUN_HARNESS = _PATHS + r"""
function Test-LocalRelay([int]$Port, [string]$Token) {
    if ($Port -lt 1 -or $Port -gt 65535 -or $Token -cnotmatch '^[a-f0-9]{64}$') { return $false }
    $nonce = [Guid]::NewGuid().ToString('N')
    $request = [Net.HttpWebRequest]::Create(('http://127.0.0.1:' + $Port + '/health/' + $nonce))
    $request.Proxy = $null
    $request.AllowAutoRedirect = $false
    $request.Timeout = 3000
    $request.ReadWriteTimeout = 3000
    try {
        $response = $request.GetResponse()
        try {
            $reader = New-Object IO.StreamReader($response.GetResponseStream())
            try {
                $chars = New-Object char[] 4097
                $count = $reader.ReadBlock($chars, 0, $chars.Length)
                if ($count -lt 1 -or $count -gt 4096) { return $false }
                $reply = (-join $chars[0..($count-1)]) | ConvertFrom-Json
            } finally { $reader.Dispose() }
        } finally { $response.Dispose() }
        $hash = New-Object Security.Cryptography.HMACSHA256
        try {
            $hash.Key = [Text.Encoding]::ASCII.GetBytes($Token)
            $digest = $hash.ComputeHash([Text.Encoding]::ASCII.GetBytes($nonce))
            $expected = [BitConverter]::ToString($digest).Replace('-', '').ToLowerInvariant()
        } finally { $hash.Dispose() }
        return $reply.proof -ceq $expected
    } catch { return $false }
}
function Find-PiSession([string]$Folder, [string]$Sid, [string]$Project) {
    $matches = @(Get-ChildItem -LiteralPath $Folder -File -Filter ('*_' + $Sid + '.jsonl') |
        Where-Object {
            Assert-HarnessPath $_.FullName
            try {
                $line = Get-Content -LiteralPath $_.FullName -Encoding UTF8 -TotalCount 1
                $head = $line | ConvertFrom-Json
                if ($head.type -eq 'session' -and $head.id -ceq $Sid -and $head.cwd) {
                    [IO.Path]::GetFullPath($head.cwd).TrimEnd([char[]]@('\','/')) -eq [IO.Path]::GetFullPath($Project).TrimEnd([char[]]@('\','/'))
                }
            } catch { $false }
        })
    if ($matches.Count -ne 1) { throw 'Exact Pi conversation not found for this Windows project' }
    return $matches[0].FullName
}
function Start-LocalAgent([string]$Binding, [string]$Launch) {
    $ErrorActionPreference = 'Stop'
    if ($Launch -cnotmatch '^[a-f0-9]{32}$') { throw 'Invalid Windows agent launch' }
    $homePath = Open-HarnessFolder $Binding $false
    $launchPath = Join-Path $homePath ('launch-' + $Launch + '.json')
    Assert-HarnessPath $launchPath
    $config = Get-Content -LiteralPath $launchPath -Raw -Encoding UTF8 | ConvertFrom-Json
    Remove-Item -LiteralPath $launchPath -Force
    if (-not (Test-LocalRelay $config.port $config.token)) {
        throw 'DeckAway model relay could not be verified on the Windows loopback address'
    }
    Set-Location -LiteralPath $config.project
    foreach ($variable in @('ANTHROPIC_API_KEY','ANTHROPIC_AUTH_TOKEN','ANTHROPIC_BASE_URL',
            'CLAUDE_CODE_USE_BEDROCK','CLAUDE_CODE_USE_VERTEX','CLAUDE_CODE_USE_FOUNDRY',
            'CLAUDE_CODE_OAUTH_TOKEN','CLAUDE_CONFIG_DIR','OPENAI_API_KEY','OPENAI_BASE_URL','GEMINI_API_KEY',
            'GOOGLE_API_KEY','PI_CODING_AGENT_DIR','PI_CODING_AGENT_SESSION_DIR')) {
        Remove-Item -LiteralPath ('Env:' + $variable) -ErrorAction SilentlyContinue
    }
    $base = 'http://127.0.0.1:' + $config.port + '/providers/' + $Binding
    if ($config.agent -eq 'claude') {
        $env:ANTHROPIC_BASE_URL = $base
        $env:ANTHROPIC_AUTH_TOKEN = $config.token
        $env:ANTHROPIC_MODEL = $config.model
        $env:CLAUDE_CODE_SUBAGENT_MODEL = $config.model
        $env:CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN = '1'
        $env:CLAUDE_CODE_ATTRIBUTION_HEADER = '0'
        $env:CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC = '1'
        foreach ($tier in @('FABLE','OPUS','SONNET','HAIKU')) {
            [Environment]::SetEnvironmentVariable(('ANTHROPIC_DEFAULT_' + $tier + '_MODEL'), $config.model, 'Process')
        }
        $arguments = @('--model', $config.model, '--settings', (Join-Path $homePath 'settings.json'),
            '--setting-sources=', '--strict-mcp-config', '--mcp-config', (Join-Path $homePath 'mcp.json'),
            '--tools', $config.tools)
        if ($config.resume) { $arguments += @('--resume', $config.sid) }
        else { $arguments += @('--session-id', $config.sid) }
        if ($config.skip) { $arguments += '--dangerously-skip-permissions' }
    } elseif ($config.agent -eq 'pi') {
        $env:PI_CODING_AGENT_DIR = $homePath
        $env:PI_OFFLINE = '1'
        $env:AGENT_DECK_LOCAL_TOKEN = $config.token
        $sessions = Join-Path $homePath 'sessions'
        Assert-HarnessPath $sessions
        $arguments = @('--provider', 'agent-deck-local', '--model', $config.model, '--session-dir', $sessions)
        if ($config.resume) { $arguments += @('--session', (Find-PiSession $sessions $config.sid $config.project)) }
        else { $arguments += @('--session-id', $config.sid) }
        if ($config.search) { $arguments += @('--extension', (Join-Path $homePath 'search.ts')) }
    } else { throw 'Unsupported Windows local agent' }
    $program = (Get-Command $config.agent -CommandType Application -ErrorAction Stop |
        __RUNNABLE__ | Select-Object -First 1).Source
    if (-not $program) { throw 'Install the selected agent in Windows first' }
    & $program @arguments
}
""".replace('__RUNNABLE__', RUNNABLE)


def command(windows, directory, agent, project, sid, resume, skip, binding, model, context, search=''):
    if agent not in ('claude', 'pi') or not IDENTITY.fullmatch(binding) or not SID.fullmatch(sid or ''):
        raise ValueError('Invalid Windows local agent binding or conversation')
    project = to_windows(project)
    if not project:
        raise ValueError('Enter an absolute Windows project directory')
    relay = read_json(directory / 'model-relay.json', {})
    token, port = relay.get('token'), relay.get('port')
    if type(port) is not int or not 1 <= port <= 65535 or not re.fullmatch(r'[a-f0-9]{64}', str(token)):
        raise ValueError('Local model relay is unavailable; restart the panel')
    launch = secrets.token_hex(16)
    context = context if type(context) is int and context >= 4 else 32768
    launch_data = {'agent': agent, 'project': project, 'sid': sid, 'resume': resume, 'skip': skip,
                   'model': model, 'port': port, 'token': token, 'tools': LOCAL_TOOLS, 'search': bool(search)}
    config = {'agent': agent, 'binding': binding, 'launch': launch, 'launchData': launch_data}
    if agent == 'pi':
        base = f'http://127.0.0.1:{port}/providers/{binding}'
        config['models'] = model_config(base, model, context)
        if search:
            from .local_search import pi_extension
            config['extension'] = pi_extension(search)
    else:
        config['settings'] = {'env': {'ENABLE_TOOL_SEARCH': 'false', 'CLAUDE_CODE_MAX_CONTEXT_TOKENS': str(context)}}
        config['mcp'] = {'mcpServers': {}}
        if search:
            from .local_search import mcp_command
            config['mcp']['mcpServers']['deckaway-search'] = mcp_command(search)
    result = invoke(PREPARE, config, windows=windows)
    if result.get('ready') is not True:
        raise ValueError('Could not prepare the local Windows agent')
    script = FRESH_PATH + '\n' + RUN_HARNESS + '\nStart-LocalAgent ' + quote(binding) + ' ' + quote(launch)
    return windows._powershell_line(script)
