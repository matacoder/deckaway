# Windows PowerShell 5.1 client for legacy Windows agents without native Python.
$ErrorActionPreference = 'Stop'
$flags = @($args)
$utf8 = New-Object Text.UTF8Encoding $false
$newline = [string][char]13 + [char]10

function Exchange-LocalRelay($Stream, [string]$Method, [string]$Path, $Body, [string]$Bearer) {
    $bytes = if ($null -ne $Body) { $utf8.GetBytes(($Body | ConvertTo-Json -Compress)) } else { @() }
    $headers = @("$Method $Path HTTP/1.1", "Host: 127.0.0.1:$($config.port)")
    if ($Bearer) { $headers += "Authorization: Bearer $Bearer" }
    if ($Method -eq 'POST') { $headers += 'Content-Type: application/json', "Content-Length: $($bytes.Length)" }
    $raw = [Text.Encoding]::ASCII.GetBytes(($headers -join $newline) + $newline + $newline)
    $Stream.Write($raw, 0, $raw.Length)
    if ($bytes.Length) { $Stream.Write([byte[]]$bytes, 0, $bytes.Length) }
    $buffer = New-Object IO.MemoryStream
    try {
        $tail = 0L
        do {
            $byte = $Stream.ReadByte()
            if ($byte -lt 0 -or $buffer.Length -ge 16384) { throw 'Invalid local worker relay headers' }
            $buffer.WriteByte($byte)
            $tail = (($tail -shl 8) -bor $byte) -band 0xffffffffL
        } until ($tail -eq 0x0d0a0d0a)
        $lines = [Text.Encoding]::ASCII.GetString($buffer.ToArray()).Split([char]10)
    } finally { $buffer.Dispose() }
    if ($lines[0] -notmatch '^HTTP/1\.[01] (\d{3}) ') { throw 'Invalid local worker relay status' }
    $status = [int]$Matches[1]
    $length = -1
    $token = $null
    foreach ($line in $lines) {
        if ($line -match '^Content-Length: (\d+)\s*$') { $length = [int]$Matches[1] }
        if ($line -cmatch '^X-DeckAway-Worker-Token: ([a-f0-9]{64})\s*$') { $token = $Matches[1] }
    }
    if ($status -ne 200) { throw "The local worker relay rejected the request (HTTP $status)" }
    if ($length -lt 0 -or $length -gt 512KB) { throw 'Invalid local worker relay body length' }
    $bodyBytes = New-Object byte[] $length
    for ($offset = 0; $offset -lt $length; $offset += $count) {
        $count = $Stream.Read($bodyBytes, $offset, $length - $offset)
        if ($count -le 0) { throw 'The local worker relay closed its response' }
    }
    return @{body=(ConvertFrom-Json -InputObject ($utf8.GetString($bodyBytes)));token=$token}
}

function Invoke-LocalRelay([string]$Method, [string]$Path, $Body, [string]$Bearer, [int]$WaitMs = 36000) {
    $socket = New-Object Net.Sockets.TcpClient
    try {
        if (-not $socket.ConnectAsync([Net.IPAddress]::Loopback, [int]$config.port).Wait(3000)) {
            throw 'The local worker relay did not respond'
        }
        $stream = $socket.GetStream()
        $stream.ReadTimeout = $stream.WriteTimeout = 3000
        $nonce = [Guid]::NewGuid().ToString('N')
        $health = Exchange-LocalRelay $stream 'GET' ('/health/' + $nonce) $null ''
        $hmac = New-Object Security.Cryptography.HMACSHA256
        try {
            $hmac.Key = [Text.Encoding]::ASCII.GetBytes($config.token)
            $proof = $hmac.ComputeHash([Text.Encoding]::ASCII.GetBytes($nonce))
            $expected = ([BitConverter]::ToString($proof)).Replace('-', '').ToLowerInvariant()
        } finally { $hmac.Dispose() }
        if ($health.body.proof -cne $expected) { throw 'The DeckAway relay could not be verified' }
        $stream.ReadTimeout = $stream.WriteTimeout = $WaitMs
        return Exchange-LocalRelay $stream $Method $Path $Body $Bearer
    } finally { $socket.Dispose() }
}

function Find-WorkerHarness([string]$Name) {
    $app = Get-Command ($Name + '.exe') -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($app) { return $app.Source }
    $local = Join-Path $env:USERPROFILE ('.local\bin\' + $Name + '.exe')
    if ([IO.File]::Exists($local)) { return $local }
    if ($Name -eq 'pi') {
        $node = Get-Command node.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        $pi = Get-Command pi.cmd -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($node -and $pi) {
            foreach ($vendor in '@earendil-works', '@mariozechner') {
                $package = Join-Path ([IO.Path]::GetDirectoryName($pi.Source)) ('node_modules\' + $vendor + '\pi-coding-agent\dist')
                foreach ($relative in 'bundle\cli.js','cli.js') {
                    $entry = Join-Path $package $relative
                    if ([IO.File]::Exists($entry)) { return @($node.Source, $entry) }
                }
            }
        }
    }
}

function Open-WorkerJob($Process) {
    if (-not ('DeckAwayWorkerJob' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DeckAwayWorkerJob {
    [StructLayout(LayoutKind.Sequential)]
    struct Basic { public long A, B; public uint Flags; public UIntPtr C, D; public uint E; public UIntPtr F; public uint G, H; }
    [StructLayout(LayoutKind.Sequential)]
    struct Limits { public Basic Basic; public ulong A, B, C, D, E, F; public UIntPtr G, H, I, J; }
    [DllImport("kernel32.dll", SetLastError=true)] static extern IntPtr CreateJobObject(IntPtr a, string b);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool SetInformationJobObject(IntPtr a, int b, ref Limits c, int d);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool AssignProcessToJobObject(IntPtr a, IntPtr b);
    [DllImport("kernel32.dll", SetLastError=true)] public static extern bool CloseHandle(IntPtr a);
    public static IntPtr Own(IntPtr child) {
        IntPtr job = CreateJobObject(IntPtr.Zero, null);
        if (job == IntPtr.Zero) return job;
        Limits limits = new Limits(); limits.Basic.Flags = 0x2000;
        if (SetInformationJobObject(job, 9, ref limits, Marshal.SizeOf(limits)) && AssignProcessToJobObject(job, child)) return job;
        CloseHandle(job); return IntPtr.Zero;
    }
}
'@
    }
    $job = [DeckAwayWorkerJob]::Own($Process.Handle)
    if ($job -eq [IntPtr]::Zero) { throw 'Could not isolate the Windows local worker process tree' }
    return $job
}

function Read-WorkerOutput($Process, [string]$Task, [int]$Timeout) {
    $bytes = $utf8.GetBytes($Task)
    $stdin = $Process.StandardInput.BaseStream
    $incoming = $stdin.WriteAsync($bytes, 0, $bytes.Length)
    $stdout = $Process.StandardOutput
    $stderr = $Process.StandardError
    $output = New-Object Text.StringBuilder
    $outBuffer = New-Object char[] 8192
    $errBuffer = New-Object char[] 8192
    $read = $stdout.ReadAsync($outBuffer, 0, $outBuffer.Length)
    $discard = $stderr.ReadAsync($errBuffer, 0, $errBuffer.Length)
    $truncated = $false
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $heartbeat = 12
    while (-not $Process.HasExited -or $read) {
        if ($clock.Elapsed.TotalSeconds -ge $Timeout) { throw 'The local worker reached its time limit' }
        if ($incoming -and $incoming.IsCompleted) {
            $incoming.GetAwaiter().GetResult()
            $stdin.Close()
            $incoming = $null
        }
        if ($read -and $read.IsCompleted) {
            $count = $read.Result
            $room = 256KB - $output.Length
            if ($count -gt $room) { $truncated = $true }
            if ($count -gt 0) {
                $null = $output.Append($outBuffer, 0, [Math]::Min($room, $count))
                $read = $stdout.ReadAsync($outBuffer, 0, $outBuffer.Length)
            } else { $read = $null }
        }
        if ($discard -and $discard.IsCompleted) {
            $discard = if ($discard.Result -gt 0) { $stderr.ReadAsync($errBuffer, 0, $errBuffer.Length) } else { $null }
        }
        if ($clock.Elapsed.TotalSeconds -ge $heartbeat) {
            $null = Invoke-LocalRelay 'POST' "/workers/$lease/heartbeat" @{} $scoped 3000
            $heartbeat = $clock.Elapsed.TotalSeconds + 12
        }
        Start-Sleep -Milliseconds 150
    }
    return @{output=$output.ToString().Replace($scoped,'[redacted]').Replace($config.token,'[redacted]');truncated=$truncated}
}

$lease = $scoped = $scratch = $process = $null
$job = [IntPtr]::Zero
$started = $false
$exitCode = 1
try {
    if (-not $flags.Count -or $flags[0] -notin 'list','run') { throw 'Use local.ps1 list or local.ps1 run' }
    $profileName = $null
    $harness = 'auto'
    $timeout = 600
    $write = $bash = $asJson = $false
    for ($index = 1; $index -lt $flags.Count; $index++) {
        switch ($flags[$index]) {
            '--profile' { $index++; $profileName = $flags[$index] }
            '--harness' { $index++; $harness = $flags[$index] }
            '--timeout' { $index++; $timeout = [int]$flags[$index] }
            '--allow-write' { $write = $true }
            '--allow-bash' { $bash = $true }
            '--json' { $asJson = $true }
            default { throw 'Unknown local worker option' }
        }
    }
    if ($harness -notin 'auto','pi','claude' -or $timeout -lt 1 -or $timeout -gt 1800) { throw 'Invalid local worker options' }
    if ($flags[0] -eq 'run' -and $env:DECKAWAY_LOCAL_WORKER) { throw 'A local worker cannot start a nested worker' }
    $locator = Join-Path $env:LOCALAPPDATA 'DeckAway\worker\model-relay.json'
    $file = Get-Item -LiteralPath $locator -Force
    if ($file.Length -gt 4096 -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Invalid private relay locator' }
    $config = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($locator))
    if ($config.token -cnotmatch '^[a-f0-9]{64}$' -or $config.port -lt 1 -or $config.port -gt 65535) {
        throw 'Invalid private relay locator'
    }
    $catalog = (Invoke-LocalRelay 'GET' '/workers' $null $config.token).body
    if ($flags[0] -eq 'list') {
        if ($asJson) { $catalog | ConvertTo-Json -Depth 10 -Compress }
        elseif ($catalog.models.Count) {
            foreach ($model in $catalog.models) { "$($model.id)  $($model.name)  $($model.model)  ($($model.source))" }
        } else { 'No verified managed or paired local models are available' }
        exit 0
    }
    $prompt = New-Object Text.StringBuilder
    if ($MyInvocation.ExpectingInput) {
        foreach ($line in $input) {
            if ($prompt.Length + ([string]$line).Length -gt 128KB) { throw 'The task exceeds 128 KiB' }
            $null = $prompt.AppendLine([string]$line)
        }
    } elseif ([Console]::IsInputRedirected) {
        $buffer = New-Object char[] 8192
        while (($count = [Console]::In.Read($buffer, 0, $buffer.Length)) -gt 0) {
            if ($prompt.Length + $count -gt 128KB) { throw 'The task exceeds 128 KiB' }
            $null = $prompt.Append($buffer, 0, $count)
        }
    }
    $task = $prompt.ToString()
    if (-not $task.Trim() -or $utf8.GetByteCount($task) -gt 128KB) { throw 'Provide a nonempty task on standard input, up to 128 KiB' }
    $rows = @($catalog.models | Where-Object { $_.id -cmatch '^[a-f0-9]{24}$' -and
        $_.model -cmatch '^[A-Za-z0-9][A-Za-z0-9._/+:-]{0,239}$' -and $_.source -in 'managed','paired' })
    if ($profileName) { $rows = @($rows | Where-Object { $profileName -cin $_.id,$_.name,$_.model }) }
    else {
        $managed = @($rows | Where-Object { $_.source -eq 'managed' })
        if ($managed.Count) { $rows = $managed }
    }
    if ($rows.Count -ne 1) { throw 'Run list and use the exact ID of an available local model' }
    $selected = $rows[0]
    if ($harness -eq 'auto') {
        $harness = 'pi'
        if (-not (Find-WorkerHarness 'pi')) { $harness = 'claude' }
    }
    $bin = @(Find-WorkerHarness $harness)
    if (-not $bin.Count) { throw 'Install Pi or Claude Code in the same operating system' }
    $answer = Invoke-LocalRelay 'POST' '/workers/lease' @{id=$selected.id; model=$selected.model; timeout=$timeout} $config.token
    $receipt = $answer.body
    $lease = $receipt.lease
    $scoped = $answer.token
    if ($lease -cnotmatch '^[a-f0-9]{24}$' -or $scoped -cnotmatch '^[a-f0-9]{64}$' -or $receipt.model -cne $selected.model) {
        throw 'The relay returned an invalid worker lease'
    }
    $base = "http://127.0.0.1:$($config.port)/workers/$lease"
    $scratch = Join-Path $env:TEMP ('deckaway-worker-' + [Guid]::NewGuid().ToString('N'))
    $null = [IO.Directory]::CreateDirectory($scratch)
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $bin[0]
    $info.WorkingDirectory = $PWD.ProviderPath
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $info.RedirectStandardOutput = $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = $info.StandardErrorEncoding = $utf8
    $envs = $info.EnvironmentVariables
    foreach ($key in @($envs.Keys)) {
        if ($key -match '^(ANTHROPIC_|CLAUDE_|OPENAI_|GEMINI_|GOOGLE_API_KEY|PI_CODING_|AGENT_DECK_LOCAL_TOKEN|PANEL_PASSWORD|TMUX$|TMUX_PANE$|CLAUDECODE$)') {
            $envs.Remove($key)
        }
    }
    $envs['DECKAWAY_LOCAL_WORKER'] = '1'
    $envs['NO_PROXY'] = '127.0.0.1,localhost'
    if ($harness -eq 'pi') {
        $provider = $receipt.pi_config.providers.'agent-deck-local'
        $placeholder = '$' + '{AGENT_DECK_LOCAL_TOKEN}'
        if (-not $provider -or $provider.baseUrl -cne $base -or $provider.api -cne 'anthropic-messages' -or
                $provider.apiKey -cne $placeholder -or @($provider.models).Count -ne 1 -or $provider.models[0].id -cne $receipt.model) {
            throw 'The relay returned an invalid worker configuration'
        }
        [IO.File]::WriteAllText((Join-Path $scratch 'models.json'), ($receipt.pi_config | ConvertTo-Json -Depth 12 -Compress), $utf8)
        $context = $receipt.context_length
        if (($context -is [int] -or $context -is [long]) -and $context -ge 4 -and $context -le (16384 + 20000)) {
            $budget = [int][Math]::Floor($context / 4)
            $settings = @{compaction=@{reserveTokens=$budget; keepRecentTokens=$budget}}
            [IO.File]::WriteAllText((Join-Path $scratch 'settings.json'), ($settings | ConvertTo-Json -Depth 3 -Compress), $utf8)
        }
        $envs['PI_CODING_AGENT_DIR'] = $scratch
        $envs['PI_OFFLINE'] = '1'
        $envs['AGENT_DECK_LOCAL_TOKEN'] = $scoped
        $tools = @('read','grep','find','ls')
        if ($write) { $tools += 'edit','write' }
        if ($bash) { $tools += 'bash' }
        $cli = @('--print','--provider','agent-deck-local','--model',$receipt.model,'--no-session','--no-extensions',
                 '--no-skills','--no-prompt-templates','--no-themes','--no-approve','--tools',($tools -join ','))
    } else {
        $envs['ANTHROPIC_BASE_URL'] = $base
        $envs['ANTHROPIC_AUTH_TOKEN'] = $scoped
        $envs['ANTHROPIC_MODEL'] = $receipt.model
        $envs['CLAUDE_CODE_SUBAGENT_MODEL'] = $receipt.model
        $envs['CLAUDE_CONFIG_DIR'] = $scratch
        $envs['CLAUDE_CODE_MAX_CONTEXT_TOKENS'] = [string]$receipt.context_length
        $envs['CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC'] = '1'
        $envs['DISABLE_AUTOUPDATER'] = '1'
        $envs['ENABLE_TOOL_SEARCH'] = 'false'
        foreach ($tier in 'FABLE','OPUS','SONNET','HAIKU') { $envs["ANTHROPIC_DEFAULT_$($tier)_MODEL"] = $receipt.model }
        $mcp = Join-Path $scratch 'mcp.json'
        [IO.File]::WriteAllText($mcp, '{"mcpServers":{}}', $utf8)
        $tools = @('Read','Grep','Glob')
        if ($write) { $tools += 'Edit','Write' }
        if ($bash) { $tools += 'Bash' }
        $cli = @('--print','--model',$receipt.model,'--output-format','json','--no-session-persistence','--disable-slash-commands',
                 '--setting-sources=','--strict-mcp-config','--mcp-config',$mcp,'--tools',($tools -join ','),
                 '--allowedTools',($tools -join ','),'--permission-mode','default')
    }
    $info.Arguments = ((@($bin | Select-Object -Skip 1) + $cli) | ForEach-Object {
        $escaped = [regex]::Replace($_, '(\\*)"', '$1$1\"')
        '"' + [regex]::Replace($escaped, '(\\+)$', '$1$1') + '"'
    }) -join ' '
    $process = New-Object Diagnostics.Process
    $process.StartInfo = $info
    if ($info.PSObject.Properties['StandardInputEncoding']) {
        $info.StandardInputEncoding = $utf8
        $started = $process.Start()
    } else {
        # .NET Framework creates and auto-flushes its stdin writer during Start().
        # Use a BOM-free encoding even if the caller uses code page 65001 with a preamble.
        $inputEncoding = [Console]::InputEncoding
        if ($inputEncoding.GetPreamble().Length) {
            try {
                [Console]::InputEncoding = $utf8
                $started = $process.Start()
            } finally { [Console]::InputEncoding = $inputEncoding }
        } else {
            $started = $process.Start()
        }
    }
    $job = Open-WorkerJob $process
    $result = Read-WorkerOutput $process $task $timeout
    $exitCode = $process.ExitCode
    $text = $result.output
    if ($harness -eq 'claude' -and -not $result.truncated) {
        try {
            $answer = ConvertFrom-Json -InputObject $text
            $text = [string]$answer.result
            if ($answer.is_error -or $answer.permission_denials.Count) { $exitCode = 1 }
        } catch { $exitCode = 1 }
    }
    @{ok=($exitCode -eq 0);profile=$receipt.name;id=$receipt.id;model=$receipt.model;
      harness=$harness;exit_code=$exitCode;output=$text;truncated=$result.truncated} | ConvertTo-Json -Compress
} catch {
    @{ok=$false;error=('Windows local worker failed (' + $_.Exception.GetType().Name + ')')} | ConvertTo-Json -Compress
} finally {
    if ($job -ne [IntPtr]::Zero) { $null = [DeckAwayWorkerJob]::CloseHandle($job) }
    if ($process) {
        try {
            if ($started) {
                if (-not $process.HasExited) { $process.Kill() }
                $null = $process.WaitForExit(3000)
            }
        } catch {} finally { $process.Dispose() }
    }
    if ($lease -cmatch '^[a-f0-9]{24}$' -and $scoped -cmatch '^[a-f0-9]{64}$') {
        try { $null = Invoke-LocalRelay 'POST' "/workers/$lease/close" @{} $scoped 3000 } catch {}
    }
    if ($scratch) { Remove-Item -LiteralPath $scratch -Recurse -Force -ErrorAction SilentlyContinue }
}
exit $exitCode
